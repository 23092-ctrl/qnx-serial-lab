#!/usr/bin/env python3
"""qnx-serial-lab demo video: real captured runs (capture.py → *.json) shown as a terminal,
the lab file, a diagram and title cards, with Piper narration n01..n12.wav."""
import json
import os
import subprocess

from PIL import Image, ImageDraw, ImageFont

V = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.expanduser("~/projects/qnx-serial-lab")
W, H = 1920, 1080
BG, FG, DIM, GREEN, RED, YEL, BLUE, CYAN = (13, 17, 23), (230, 237, 243), (125, 133, 144), (63, 185, 80), (248, 81, 73), (210, 153, 34), (88, 166, 255), (57, 197, 207)
SANS = "/usr/share/fonts/noto/NotoSans-{}.ttf"
MONO = "/usr/share/fonts/noto/NotoSansMono-{}.ttf"


def f(path, w, s):
    return ImageFont.truetype(path.format(w), s)


def frame_path(name, k):
    return f"{V}/frames/{name}_{k:03d}.png"


def caption(d, text, sub=None):
    d.rectangle((0, 0, W, 96), fill=(22, 27, 34))
    d.text((48, 48), text, font=f(SANS, "Bold", 40), fill=FG, anchor="lm")
    if sub:
        d.text((W - 48, 48), sub, font=f(SANS, "Regular", 28), fill=DIM, anchor="rm")
    d.text((W - 40, H - 28), "qnx-serial-lab", font=f(SANS, "SemiBold", 24), fill=(70, 80, 92), anchor="rs")


def colour(line):
    l = line.strip()
    if l.startswith("$ "):
        return GREEN
    if "PASS" in l and l.startswith("PASS"):
        return GREEN
    if l.startswith("FAIL") or "MISSING" in l:
        return RED
    if "fault" in l:
        return YEL
    if "expect" in l and l.endswith("ok"):
        return GREEN
    if any(w in l for w in ("bad checksum", "SILENT", "FIX LOST", "no answer", "bad or short", "bad CRC")):
        return (255, 166, 87)
    if l.startswith("summary") or l.startswith("QNX program output"):
        return CYAN
    return FG


def terminal(name, capture, title, sub, duration, keep=None, max_lines=27):
    """States of a terminal replaying `capture` within `duration` s: [(png, seconds)]."""
    data = json.load(open(f"{V}/{capture}.json"))
    lines = [(t, l.replace(os.path.expanduser("~"), "~")) for t, l in data["lines"]]
    if keep:
        lines = [x for x in lines if keep(x[1])]
    # Real order and rhythm, long waits shortened (a gap counts at most 1 s), fitted into 60 %
    # of the scene so the result stays on screen.
    acc, prev, squeezed = 0.0, 0.0, []
    for t, l in lines:
        acc += min(t - prev, 1.0)
        prev = t
        squeezed.append((acc, l))
    lines = squeezed
    t_last = max(lines[-1][0], 0.001)
    scale = min(1.0, duration * 0.6 / t_last)
    states, shown = [], []
    font = f(MONO, "Regular", 27)
    times = []
    for k, (t, l) in enumerate(lines):
        shown.append(l)
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        caption(d, title, sub)
        y = 130
        for s in shown[-max_lines:]:
            d.text((56, y), s[:118], font=font, fill=colour(s))
            y += 34
        p = frame_path(name, k)
        img.save(p)
        times.append((p, t * scale))
    for (p, t), nxt in zip(times, times[1:] + [(None, duration)]):
        states.append((p, max(nxt[1] - t, 0.04)))
    return states


def card(name, lines, duration):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    total = sum(h for _, _, h, _ in lines)
    y = (H - total) // 2
    for text, font, h, col in lines:
        d.text((W // 2, y + h // 2), text, font=font, fill=col, anchor="mm")
        y += h
    p = frame_path(name, 0)
    img.save(p)
    return [(p, duration)]


def bullets(name, title, items, duration):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    caption(d, title)
    y = 250
    for big, small in items:
        d.text((140, y), big, font=f(SANS, "Bold", 46), fill=FG)
        d.text((140, y + 62), small, font=f(SANS, "Regular", 32), fill=DIM)
        y += 165
    p = frame_path(name, 0)
    img.save(p)
    return [(p, duration)]


def labfile(name, path, duration):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    caption(d, "A lab file", os.path.relpath(path, REPO))
    font = f(MONO, "Regular", 27)
    y = 130
    for l in open(path, encoding="utf-8").read().splitlines():
        code, _, comment = l.partition("#")
        x = 56
        col = BLUE if code.startswith("[") else FG
        d.text((x, y), code, font=font, fill=col)
        if comment:
            x += d.textlength(code, font=font)
            d.text((x, y), "#" + comment, font=font, fill=DIM)
        y += 34
    p = frame_path(name, 0)
    img.save(p)
    return [(p, duration)]


def diagram(name, duration):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    caption(d, "How it fits together")
    box = lambda x0, y0, x1, y1, col: d.rounded_rectangle((x0, y0, x1, y1), 18, outline=col, width=4)
    t = lambda x, y, s, size=34, col=FG, w="SemiBold", a="mm": d.text((x, y), s, font=f(SANS, w, size), fill=col, anchor=a)
    box(90, 170, 820, 980, CYAN)
    t(455, 215, "host (Linux)", 38, CYAN, "Bold")
    box(1100, 170, 1830, 980, GREEN)
    t(1465, 215, "QNX 8.0 in QEMU", 38, GREEN, "Bold")
    rows = [("gps", "/dev/ser2", 4555), ("modbus", "/dev/ser3", 4556), ("echo · replay · yours", "/dev/ser4", 4557)]
    for k, (dev, port, tcp) in enumerate(rows):
        y = 330 + k * 190
        box(130, y - 50, 780, y + 50, (48, 54, 61))
        t(455, y - 14, dev, 34)
        t(455, y + 24, "faults, trace", 24, YEL, "Regular")
        box(1140, y - 50, 1790, y + 50, (48, 54, 61))
        t(1465, y - 14, port + "  ·  devc-ser8250", 32)
        t(1465, y + 24, "16550 UART", 24, DIM, "Regular")
        d.line((780, y, 1140, y), fill=FG, width=4)
        d.polygon([(1140, y), (1118, y - 12), (1118, y + 12)], fill=FG)
        d.polygon([(780, y), (802, y - 12), (802, y + 12)], fill=FG)
        t(960, y - 26, f"TCP {tcp}", 26, DIM, "Regular")
    t(455, 900, "qsl: checks the program's output", 28, FG, "Regular")
    t(1465, 900, "your program: open · read · write", 28, FG, "Regular")
    d.line((820, 900, 1100, 900), fill=DIM, width=3)
    t(960, 872, "ssh", 26, DIM, "Regular")
    p = frame_path(name, 0)
    img.save(p)
    return [(p, duration)]


def dur(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True).stdout)


os.makedirs(f"{V}/frames", exist_ok=True)
GAP = 0.8
D = {n: dur(f"{V}/n{n}.wav") + GAP for n in [f"{k:02d}" for k in range(1, 13)]}
W1 = (240, 246, 252)
not_trace = lambda l: not l.startswith("running ") or True
scenes = [
    card("title", [("qnx-serial-lab", f(SANS, "Bold", 120), 170, W1),
                   ("Serial devices for QNX 8.0 programs, without the hardware", f(SANS, "Regular", 46), 80, (190, 200, 210)),
                   ("QNX Global Hackathon 2026 · Developer Tooling & Host Tools", f(SANS, "Regular", 32), 70, GREEN)], D["01"]),
    bullets("problem", "The problem", [("The device is on a bench", "GPS receivers, sensors, motor controllers, PLCs: not on your desk, not in CI"),
                                       ("Its faults are rare", "a flipped bit, an unplugged cable, a silent sensor: hard to reproduce on demand"),
                                       ("CI has no serial port", "so the error handling of serial code is the least tested part")], D["02"]),
    diagram("diagram", D["03"]),
    labfile("lab", f"{REPO}/labs/gps.toml", D["04"]),
    terminal("up", "up", "qsl up: boot QNX 8.0 with three serial ports", "real run", D["05"]),
    terminal("gps", "gps", "A GPS, with faults, read on QNX by nmea_watch", "real run", D["06"],
             keep=lambda l: not l.startswith("    [") or "rate" in l),
    terminal("modbus", "modbus", "A Modbus RTU sensor, polled on QNX by modbus_poll", "real run", D["07"]),
    terminal("three", "three-devices", "Three devices at once, two QNX programs at once", "real run", D["08"]),
    terminal("replay", "gps-replay", "Replay: the recorded session, byte for byte", "real run", D["09"],
             keep=lambda l: not l.startswith("    [")),
    terminal("thermo", "thermostat", "Your own device: a 52-line Python class", "real run", D["10"]),
    bullets("hood", "Under the hood", [("3 × 16550 UARTs in QEMU", "ser2 = COM2; ser3, ser4 = isa-serial on IRQ 5 and 7, a second devc-ser8250"),
                                        ("One select() loop on the host", "device, then faults, then QNX; every byte to a JSON-lines trace"),
                                        ("19 host tests in CI", "CRC-16/MODBUS, NMEA checksums, exceptions, fault timeline, replay sync")], D["11"]),
    card("end", [("qnx-serial-lab", f(SANS, "Bold", 110), 160, W1),
                 ("Your serial code, tested on QNX, before the hardware arrives.", f(SANS, "Regular", 44), 80, (190, 200, 210)),
                 ("github.com/23092-ctrl/qnx-serial-lab · MIT", f(SANS, "Regular", 34), 70, GREEN)], D["12"]),
]
with open(f"{V}/list.txt", "w") as fl:
    for states in scenes:
        for p, d in states:
            fl.write(f"file '{p}'\nduration {d:.3f}\n")
    fl.write(f"file '{scenes[-1][-1][0]}'\n")
with open(f"{V}/alist.txt", "w") as fl:
    for n in sorted(D):
        p = f"{V}/pad{n}.wav"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f"{V}/n{n}.wav", "-af", f"apad,atrim=0:{D[n]:.3f}", "-ar", "22050", "-ac", "1", p], check=True)
        fl.write(f"file '{p}'\n")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{V}/alist.txt", "-c:a", "pcm_s16le", f"{V}/voice.wav"], check=True)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", f"{V}/list.txt", "-i", f"{V}/voice.wav",
                "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "160k",
                "-shortest", f"{V}/qnx-serial-lab-demo.mp4"], check=True)
print("total", round(sum(D.values()), 1), "s")
