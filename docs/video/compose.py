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
MONO = "/usr/share/fonts/TTF/JetBrainsMono-{}.ttf"  # has ✗ and arrows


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
    if "fault" in l.lower():
        return YEL
    if "✗" in l:
        return RED
    if "expect" in l and l.endswith("ok"):
        return GREEN
    if any(w in l for w in ("bad checksum", "SILENT", "FIX LOST", "no answer", "bad or short", "bad CRC")):
        return (255, 166, 87)
    if l.startswith("summary") or l.startswith("QNX program output"):
        return CYAN
    return FG


def terminal(name, capture, title, sub, duration, keep=None, max_lines=27, size=27):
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
    font = f(MONO, "Regular", size)
    cols = int((W - 100) / font.getlength("M"))
    pitch = round(size * 1.26)
    max_lines = min(max_lines, (H - 170) // pitch)
    times = []
    for k, (t, l) in enumerate(lines):
        shown.append(l)
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        caption(d, title, sub)
        y = 130
        for s in shown[-max_lines:]:
            d.text((56, y), s[:cols], font=font, fill=colour(s))
            y += pitch
        p = frame_path(name, k)
        img.save(p)
        times.append((p, t * scale))
    for (p, t), nxt in zip(times, times[1:] + [(None, duration)]):
        states.append((p, max(nxt[1] - t, 0.04)))
    return states


def split(name, left, right, title, duration, max_lines=27, window=None):
    """Two captures side by side on one timeline. `window` = (start, end) s of real time shown
    (the lines before start are on screen already), at real speed if it fits."""
    caps = []
    for cap in (left, right):
        data = json.load(open(f"{V}/{cap}.json"))
        caps.append([(t, l.replace(os.path.expanduser("~"), "~")) for t, l in data["lines"]])
    w0, w1 = window or (0.0, max(c[-1][0] for c in caps))
    caps = [[(max(t - w0, 0.0), l) for t, l in c if t <= w1] for c in caps]
    t_end = w1 - w0
    scale = min(1.0, duration * 0.9 / t_end)
    events = sorted({round(t, 3) for c in caps for t, _ in c})
    font = f(MONO, "Regular", 19)
    states = []
    for k, te in enumerate(events):
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)
        caption(d, title, "real run, two terminals")
        d.line((W * 0.36, 110, W * 0.36, H - 60), fill=(48, 54, 61), width=2)
        cw = font.getlength("M")
        for c, x0, width in ((caps[0], 40, int((W * 0.36 - 60) / cw)), (caps[1], int(W * 0.36) + 24, int((W * 0.64 - 50) / cw))):
            shown = [l for t, l in c if t <= te][-max_lines:]
            y = 130
            for s_ in shown:
                d.text((x0, y), s_[:width], font=font, fill=colour(s_))
                y += 30
        p = frame_path(name, k)
        img.save(p)
        states.append((p, te * scale))
    out = []
    for (p, t), nxt in zip(states, states[1:] + [(None, duration)]):
        out.append((p, max(nxt[1] - t, 0.04)))
    return out


def clip(name, src, start, end, speed, title, duration):
    """A real screen recording (src), trimmed and sped up, under a caption bar."""
    d = f"{V}/frames/{name}_src"
    os.makedirs(d, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-to", str(end), "-i", src,
                    "-vf", f"setpts=PTS/{speed},fps=30", f"{d}/%04d.png"], check=True)
    frames = sorted(os.listdir(d))
    states = []
    for k, fn in enumerate(frames):
        img = Image.new("RGB", (W, H), BG)
        dr = ImageDraw.Draw(img)
        caption(dr, title, f"unedited screen recording, {speed:g}× speed")
        rec = Image.open(f"{d}/{fn}").convert("RGB")
        w = W - 80
        rec = rec.resize((w, round(rec.height * w / rec.width)), Image.LANCZOS)
        img.paste(rec, (40, 120))
        out = frame_path(name, k)
        img.save(out)
        states.append([out, 1 / 30])
    states[-1][1] += max(duration - len(frames) / 30, 0)  # hold the end
    return [tuple(x) for x in states]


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
D = {n: dur(f"{V}/n{n}.wav") + GAP for n in [f"{k:02d}" for k in range(1, 14)]}
W1 = (240, 246, 252)
not_trace = lambda l: not l.startswith("running ") or True
scenes = [
    card("title", [("qnx-serial-lab", f(SANS, "Bold", 120), 170, W1),
                   ("Test your QNX 8.0 serial code without the hardware", f(SANS, "Regular", 46), 80, (190, 200, 210)),
                   ("QNX Global Hackathon 2026 · Developer Tooling & Host Tools", f(SANS, "Regular", 32), 70, GREEN)], D["01"]),
    bullets("problem", "The problem", [("The device is on a bench", "GPS receivers, sensors, motor controllers, PLCs: not on your desk, not in CI"),
                                       ("Its faults are rare", "a flipped bit, an unplugged cable, a silent sensor: hard to reproduce on demand"),
                                       ("CI has no serial port", "so the error handling of serial code is the least tested part")], D["02"]),
    diagram("diagram", D["03"]),
    clip("rec", f"{V}/live_raw.mp4", 1.0, 18.3, 1.35, "qsl demo, live on QNX 8.0", D["04"]),
    labfile("lab", f"{REPO}/labs/gps.toml", D["05"]),
    terminal("gps", "gps", "qsl run: a GPS with faults, read on QNX by nmea_watch", "real run", D["06"],
             keep=lambda l: not l.startswith("    [") or "rate" in l),
    terminal("show", "show2", "qsl show: the trace, decoded", "real output", D["07"], max_lines=30, size=20),
    split("live", "live_inject", "live_watch", "qsl inject (left) and qsl watch (right), while the program runs", D["08"], window=(8.0, 20.5)),
    terminal("libsp", "libsp", "Existing code, unchanged: gps_monitor from libserialport-qnx", "real run", D["09"],
             keep=lambda l: "kn  course" not in l and not l.startswith("    [")),
    terminal("modem", "modem", "A cellular modem (AT commands), driven on QNX by at_probe", "real run", D["10"],
             keep=lambda l: not l.startswith("  expect")),
    terminal("suite", "suite", "qsl test: every lab as a test suite, JUnit for CI", "real run", D["11"]),
    bullets("hood", "Under the hood", [("3 × 16550 UARTs in QEMU", "ser2 = COM2; ser3, ser4 = isa-serial on IRQ 5 and 7, a second devc-ser8250"),
                                        ("One select() loop on the host", "device, faults, line speed (baud), QNX; every byte to a JSON-lines trace"),
                                        ("27 host tests in CI · pip install", "CRC-16/MODBUS, NMEA checksums, AT commands, decoder, pacing, faults, replay")], D["12"]),
    card("end", [("qnx-serial-lab", f(SANS, "Bold", 110), 160, W1),
                 ("Your serial code, tested on QNX, before the hardware arrives.", f(SANS, "Regular", 44), 80, (190, 200, 210)),
                 ("pip install .  ·  qsl demo  ·  docs/write-a-device.md", f(MONO, "Regular", 32), 64, (190, 200, 210)),
                 ("github.com/23092-ctrl/qnx-serial-lab · MIT", f(SANS, "Regular", 34), 70, GREEN)], D["13"]),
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
