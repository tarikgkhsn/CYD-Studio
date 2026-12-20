#!/bin/bash
# Agi kapali, tek kullanimlik bir sanal kart ac. UART: <soket_klasoru>/<ad>.sock
# Kullanim: ./qemu_ac.sh <ad> [soket_klasoru]      Kapatma: docker rm -f <ad>
cd "$(dirname "$0")"
AD=${1:?ad}; SK=${2:-$PWD/soket}
mkdir -p "$SK"; rm -f "$SK/$AD.sock"
test -f flash.bin || ./hazirla.sh >/dev/null
docker rm -f "$AD" >/dev/null 2>&1
docker run -d --name "$AD" --network none --cpus=1 --memory=384m --pids-limit=64 \
  --read-only --tmpfs /var/tmp:size=16m --cap-drop=ALL --security-opt no-new-privileges \
  -v "$PWD/${GORUNTU:-altin.bin}":/w/flash.bin:ro -v "$SK":/s \
  cyd-qemu-kucuk:1 \
  qemu-system-xtensa -nographic -machine esp32 -snapshot -icount shift=3,sleep=on -accel tcg,tb-size=64 \
  -drive file=/w/flash.bin,if=mtd,format=raw -nic none \
  -serial unix:/s/$AD.sock,server,wait=off -monitor none >/dev/null
for i in $(seq 50); do test -S "$SK/$AD.sock" && exit 0; sleep 0.1; done
echo "soket olusmadi"; exit 1
