"""Plays back what a device sent during a recorded run, with the same timing.

Record a session with real hardware or a simulator (`qsl run` writes traces/), then replay it
to test the QNX program against exactly the same bytes, faults included. What the QNX program
writes is recorded but not answered.
"""
import json

from .base import Device


class Replay(Device):
    kind = "replay"

    @classmethod
    def options(cls):
        # sync = "qnx": start playing when the QNX program first writes to the port, so the
        # replay is aligned with the program, not with when the lab started.
        return {"trace": "", "port": "", "speed": 1.0, "sync": "start"}

    def __init__(self, **options):
        super().__init__(**options)
        if not self.opts["trace"]:
            raise ValueError("replay: trace = \"path/to/trace.jsonl\" is required")
        self.chunks = []
        with open(self.opts["trace"], encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if r.get("dir") == "dev>qnx" and (not self.opts["port"] or r.get("port") == self.opts["port"]):
                    self.chunks.append((r["t"] / self.opts["speed"], bytes.fromhex(r["hex"])))
        if not self.chunks:
            raise ValueError(f"replay: no device output in {self.opts['trace']}")
        self.at = 0
        if self.opts["sync"] not in ("start", "qnx"):
            raise ValueError('replay: sync = "start" or "qnx"')
        # The recorded time of the QNX program's first write, and when it writes now.
        first_rx = next((r for r in self._records() if r.get("dir") == "qnx>dev"), None)
        self.offset = first_rx["t"] / self.opts["speed"] if first_rx else 0.0
        self.t0 = 0.0 if self.opts["sync"] == "start" else None

    def _records(self):
        with open(self.opts["trace"], encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if not self.opts["port"] or r.get("port") == self.opts["port"]:
                    yield r

    def receive(self, data, now):
        if self.t0 is None:
            # Recorded time offset kept: what came after the program's first write comes after
            # this write by the same delay.
            self.t0 = now - self.offset

    def poll(self, now):
        if self.t0 is None:
            return b""
        now -= self.t0
        out = b""
        while self.at < len(self.chunks) and self.chunks[self.at][0] <= now + 1e-9:
            out += self.chunks[self.at][1]
            self.at += 1
        return out

    def done(self, now):
        return self.at >= len(self.chunks)
