"""Cooperative exclusive ownership of an entire CAN interface, shared by Leg and updater."""

import hashlib
import os
import tempfile
from pathlib import Path


class BusLock:
    def __init__(self, channel):
        self.channel = channel
        self._file = None

    def acquire(self):
        import fcntl

        if self._file is not None:
            raise RuntimeError("Lock is already acquired")
        directory = Path(tempfile.gettempdir()) / f"noga-locks-{os.getuid()}"
        directory.mkdir(mode=0o700, exist_ok=True)
        name = hashlib.sha256(self.channel.encode()).hexdigest()[:24]
        file = (directory / name).open("a+")
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            raise RuntimeError(
                f"CAN interface {self.channel} is already owned by Leg/service"
            ) from None
        self._file = file
        return self

    def close(self):
        if self._file:
            self._file.close()
            self._file = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *args):
        self.close()
