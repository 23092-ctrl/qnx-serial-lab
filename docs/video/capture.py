"""Runs a command, records each output line with the time it appeared: capture.py NAME CMD…"""
import json, subprocess, sys, time, os
name, cmd = sys.argv[1], sys.argv[2:]
out = os.path.join(os.path.dirname(__file__), name + ".json")
t0 = time.monotonic()
lines = [(0.0, "$ " + " ".join(cmd).replace("./qsl.sh", "qsl"))]
p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(os.environ, PYTHONUNBUFFERED="1"))
for l in p.stdout:
    lines.append((round(time.monotonic() - t0, 3), l.rstrip("\n")))
    print(l, end="")
p.wait()
lines.append((round(time.monotonic() - t0, 3), ""))
json.dump({"code": p.returncode, "lines": lines}, open(out, "w"), ensure_ascii=False, indent=0)
