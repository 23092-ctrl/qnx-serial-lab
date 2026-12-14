#!/bin/sh
# Runs qsl from a checkout, from any directory: path/to/qsl.sh run labs/gps.toml
PYTHONPATH="$(cd "$(dirname "$0")" && pwd)${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m qsl "$@"
