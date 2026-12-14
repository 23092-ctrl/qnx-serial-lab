#!/bin/bash
# Runs inside the recorded xterm.
cd ~/projects/qnx-serial-lab
while [ ! -e /tmp/claude-1001/-home-cheikh/9ddbb47e-477e-43f7-9b37-a2b695fedd13/scratchpad/qslvid/go ]; do sleep 0.1; done; sleep 1.5
printf '\033[1;32m$ qsl demo\033[0m\n'
./qsl.sh demo
touch /tmp/claude-1001/-home-cheikh/9ddbb47e-477e-43f7-9b37-a2b695fedd13/scratchpad/qslvid/demo.done
sleep 30
