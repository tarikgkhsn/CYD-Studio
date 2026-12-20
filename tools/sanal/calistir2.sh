#!/bin/bash
# QEMU'yu arka planda ac, REPL TCP 5555'te; qrepl.py ile komut gonder.
cd "$(dirname "$0")"
docker rm -f cyd-sanal >/dev/null 2>&1
docker run -d --name cyd-sanal --network host -v "$PWD":/w -w /w cyd-qemu:1 \
  qemu-system-xtensa -nographic -machine esp32 -drive file=flash.bin,if=mtd,format=raw \
  -nic user,model=open_eth,hostfwd=tcp:127.0.0.1:18080-:80 \
  -serial tcp:127.0.0.1:5555,server,wait=off -monitor none > /dev/null
sleep 3
python3 qrepl.py "$@"
