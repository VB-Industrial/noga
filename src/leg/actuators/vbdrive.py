"""Bounded synchronous facade over existing PyCyphal, telemetry plus explicit disable.

Motion is intentionally unavailable until the actual stand's interlock is validated.
No fallback to mock. Polling is outside the research loop, on one local I/O thread.
"""

import asyncio
import concurrent.futures
import threading

from ..cyphal import VBDriveSession
from ..interfaces import DeviceError, UnsupportedOperation
from ..service import BusLock


class VBDriveReadOnly:
    def __init__(self, channel, local_node_id, node_id, expected_firmware_rev, *, timeout_s=0.2):
        # This upstream reports the nearest semantic version tag, not a git SHA.
        if expected_firmware_rev != "5.0.0":
            raise ValueError("Firmware contract not reviewed; expected VBDrive 5.0.0")
        self.expected_firmware_rev = expected_firmware_rev
        self.session = VBDriveSession(channel, local_node_id, node_id, timeout_s=timeout_s)
        self._lock = BusLock(channel)
        self._loop = None
        self._thread = None
        self._poll_task = None
        self._verified = False
        self._latest = self.session.motor
        self._ready = threading.Event()
        self.call_timeout_s = max(2.0, timeout_s * 10)

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.call_soon(self._ready.set)
        self._loop.run_forever()
        pending = asyncio.all_tasks(self._loop)
        for task in pending:
            task.cancel()
        if pending:
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        self._loop.run_until_complete(self._loop.shutdown_asyncgens())
        self._loop.close()

    def _call(self, coroutine):
        if self._loop is None or not self._loop.is_running():
            coroutine.close()
            raise DeviceError("VBDrive I/O loop is not running")
        future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        try:
            return future.result(self.call_timeout_s)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise DeviceError("VBDrive I/O call timed out; disable is not guaranteed") from None

    async def _open(self):
        await self.session.open()
        await self.session.identify()
        rev = await self.session.read_register("firmware_rev")
        if rev != self.expected_firmware_rev:
            raise DeviceError(
                f"Firmware mismatch: expected {self.expected_firmware_rev}, got {rev}"
            )
        await self.session.read_register("vbdrive_model")
        self._verified = True
        # The firmware may start enabled. This adapter NEVER writes is_on=1.
        await self.session.disable()
        self._poll_task = asyncio.create_task(self._poll())

    async def _poll(self):
        while True:
            await self.session.poll()
            self._latest = self.session.snapshot()
            await asyncio.sleep(0.02)

    def open(self):
        self._lock.acquire()
        self._ready.clear()
        self._verified = False
        try:
            self._thread = threading.Thread(target=self._run, name="leg-cyphal", daemon=True)
            self._thread.start()
            if not self._ready.wait(self.call_timeout_s):
                raise DeviceError("VBDrive I/O thread startup timed out")
            self._call(self._open())
        except BaseException:
            self.close()
            raise

    def read(self):
        return self._latest

    def enable(self):
        raise UnsupportedOperation("Hardware motion blocked until watchdog/E-stop commissioning")

    def disable(self):
        if not self._verified:
            raise DeviceError("Identity not verified; refusing register writes")
        self._call(self.session.disable())

    def stop(self):
        self.disable()  # explicit documented coasting policy; NOT a brake

    def _unsupported(self, *args):
        raise UnsupportedOperation("VBDrive adapter is telemetry-only until stand commissioning")

    set_position = set_velocity = set_torque = set_current = _unsupported
    set_servo = _unsupported

    async def _close(self):
        if self._poll_task:
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None
        self.session.close()

    def close(self):
        try:
            if self._loop and self._loop.is_running():
                try:
                    self._call(self._close())
                finally:
                    self._loop.call_soon_threadsafe(self._loop.stop)
                    self._thread.join(self.call_timeout_s)
                    if self._thread.is_alive():
                        raise DeviceError("VBDrive I/O thread did not terminate")
        finally:
            self._lock.close()
