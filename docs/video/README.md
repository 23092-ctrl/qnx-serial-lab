# How the demo video was made

Every terminal scene is a real run: `capture.py NAME ./qsl.sh run labs/NAME.toml` records each
output line with the time it appeared; `compose.py` replays those lines as a terminal (in
order, long waits shortened), adds the lab file, a diagram and title cards, and the narration
(`narration.txt`, read by Piper with the voice en_US-ljspeech-high, trained from scratch on the
public-domain LJ Speech dataset). The fourth scene is an unedited screen recording: an xterm
running `live_demo.sh` (`qsl demo`), captured with `ffmpeg -f x11grab`, shown at 1.35× speed.
