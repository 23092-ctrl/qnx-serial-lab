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
        return {"trace": "", "port": "", "speed": 1.0}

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

    def poll(self, now):
        out = b""
        while self.at < len(self.chunks) and self.chunks[self.at][0] <= now:
            out += self.chunks[self.at][1]
            self.at += 1
        return out

    def done(self, now):
        return self.at >= len(self.chunks)
