"""Runs one lab: the devices on the host, the lab's QNX program over ssh, the checks."""
import datetime
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field

from . import link, vm


@dataclass
class Result:
    lab: str
    trace: str
    seconds: float = 0.0
    code: int | None = None
    output: str = ""
    #: (kind, pattern, passed): kind is "expect" or "reject".
    checks: list = field(default_factory=list)
    ports: list = field(default_factory=list)
    error: str = ""

    @property
    def ok(self):
        return not self.error and self.code == 0 and all(p for _, _, p in self.checks)


def trace_path(lab):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(os.path.dirname(os.path.abspath(lab.path)), "traces")
    os.makedirs(out_dir, exist_ok=True)
    return os.path.join(out_dir, f"{os.path.splitext(os.path.basename(lab.path))[0]}-{stamp}.jsonl")


def run_lab(lab, duration=None, qnx=None, on_event=None, control=None):
    """Runs `lab`; `qnx` overrides the lab's QNX command ("" for none). Returns a Result."""
    duration = duration or lab.duration
    qnx = lab.qnx if qnx is None else qnx
    res = Result(lab=lab.path, trace=trace_path(lab))
    t0 = time.monotonic()
    try:
        if not vm.running(lab):
            vm.up(lab, log=lambda s: on_event and on_event("vm", 0.0, s.strip()))
        else:
            vm.start_drivers(lab)
        vm.upload(lab, lab.upload)
        th = None
        if qnx:
            def remote():
                try:
                    r = vm.ssh(lab, qnx, timeout=duration + 30)
                    res.code, res.output = r.returncode, r.stdout + r.stderr
                except subprocess.TimeoutExpired:
                    res.code, res.output = None, "(timed out)"
            th = threading.Thread(target=remote, daemon=True)

        def stop():
            # The QNX program starts once the devices are connected; the run ends with it.
            if th and not th.is_alive() and th.ident is None:
                th.start()
            return th is not None and th.ident is not None and not th.is_alive()

        res.ports = link.run(lab, duration, res.trace, on_event=on_event, stop=stop, control=control)
        if th:
            th.join(timeout=30)
            for rx in lab.expect:
                res.checks.append(("expect", rx.pattern, bool(rx.search(res.output))))
            for rx in lab.reject:
                res.checks.append(("reject", rx.pattern, not rx.search(res.output)))
        else:
            res.code = 0
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        res.error = str(e)
    res.seconds = time.monotonic() - t0
    return res


def junit(results, path):
    """Writes results as JUnit XML, the format CI systems read."""
    from xml.sax.saxutils import escape, quoteattr
    fails = sum(not r.ok for r in results)
    total = sum(r.seconds for r in results)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<testsuite name="qnx-serial-lab" tests="{len(results)}" failures="{fails}" time="{total:.2f}">']
    for r in results:
        name = os.path.splitext(os.path.basename(r.lab))[0]
        lines.append(f'  <testcase classname="labs" name={quoteattr(name)} time="{r.seconds:.2f}">')
        if not r.ok:
            why = r.error or "; ".join(f"{k} {p!r} failed" for k, p, ok in r.checks if not ok) or f"QNX exit status {r.code}"
            lines.append(f"    <failure message={quoteattr(why)}>{escape(r.output)}</failure>")
        lines.append(f"    <system-out>{escape(r.output)}\ntrace: {escape(r.trace)}</system-out>")
        lines.append("  </testcase>")
    lines.append("</testsuite>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
