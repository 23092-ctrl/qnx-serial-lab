# How the demo video was made

Every terminal scene is a real run: `capture.py NAME ./qsl.sh run labs/NAME.toml` records each
output line with the time it appeared; `compose.py` replays those lines as a terminal (in
order, long waits shortened), adds the lab file, a diagram and title cards, and the narration
(`narration.txt`, read by Piper, voice en_US-lessac-medium).
