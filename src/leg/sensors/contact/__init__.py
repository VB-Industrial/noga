import time

from ...state import ContactState, Reading


class NullContactSensor:
    def open(self):
        pass

    def read(self):
        return ContactState()  # unknown, never False

    def close(self):
        pass


class MockContactSensor(NullContactSensor):
    def __init__(
        self, contact: bool | None = None, load: float | None = None, *, clock=time.monotonic
    ):
        self.contact, self.load, self.clock = contact, load, clock

    def read(self):
        now = self.clock()
        return ContactState(
            Reading(self.contact, now, self.contact is not None),
            Reading(self.load, now, self.load is not None),
            "mock",
        )
