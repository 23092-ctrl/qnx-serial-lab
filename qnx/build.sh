#!/usr/bin/env bash
# Cross-compiles the QNX test programs for x86_64 (the QEMU VM) and aarch64le.
#   source ~/qnx800/qnxsdp-env.sh && qnx/build.sh       (output: build/x86_64/, build/aarch64le/)
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
: "${QNX_TARGET:?source ~/qnx800/qnxsdp-env.sh first (in bash)}"
for arch in x86_64 aarch64le; do
	mkdir -p "$ROOT/build/$arch"
	for prog in modbus_poll nmea_watch at_probe; do
		qcc -Vgcc_nto$arch -std=c99 -D_QNX_SOURCE -Wall -Wextra -Werror -O2 \
			-o "$ROOT/build/$arch/$prog" "$ROOT/qnx/$prog.c"
	done
done
echo "built: build/x86_64/{modbus_poll,nmea_watch,at_probe} and build/aarch64le/"
