#!/bin/bash
# flash.bin hazirla: 4 MB bos flash, firmware 0x1000'e. Kullanim: ./hazirla.sh [firmware.bin]
cd "$(dirname "$0")"
python3 - "${1:-micropython-esp32-sanal.bin}" <<'P'
import sys
b = open(sys.argv[1], "rb").read()
f = bytearray(b"\xff" * 4 * 1024 * 1024)
f[0x1000:0x1000 + len(b)] = b
open("flash.bin", "wb").write(f)
print("flash.bin <-", sys.argv[1], len(b), "bayt")
P
