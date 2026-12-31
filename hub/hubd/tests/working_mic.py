"""A hub mic that works, for tests that press REC (hubd refuses it without one)."""


class WorkingMic:
    def __init__(self):
        self.take_id = None

    def device(self):
        return "hw:1"

    def start(self, take_id):
        self.take_id = take_id

    def stop(self):
        self.take_id = None

    def status(self):
        return {"state": "recording" if self.take_id else "ready", "device": "hw:1", "take_id": self.take_id,
                "seconds": None, "error": None}
