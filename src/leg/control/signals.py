"""Opt-in signal handling for research entry points, restores previous handlers."""

import signal
from contextlib import contextmanager


@contextmanager
def termination_signals():
    def terminate(signum, frame):
        raise KeyboardInterrupt(f"Received signal {signum}")

    previous = {sig: signal.signal(sig, terminate) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
