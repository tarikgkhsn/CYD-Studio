#!/bin/bash
# Altin flash goruntusu: dosya sistemi bicimlenmis, config.json (ag kapali,
# USB koprusu acik), tek satirlik main.py yazilmis. boot.py YOK: tek isi
# machine.freq(); QEMU'da frekans degisimi flash onbellegini kapatip acarken
# 'Cache error' ile cokuyordu (olculdu 21 Ara 2026), sanal kartta gereksiz. Havuzdaki kartlar
# bundan -snapshot ile acilir: bicimlendirme ve REPL hazirligi her acilista
# tekrarlanmaz, kart dogrudan CYD Studio'ya gecer.
# Kullanim: ./altin_hazirla.sh [firmware.bin]  ->  altin.bin
set -e
cd "$(dirname "$0")"
./hazirla.sh "${1:-micropython-esp32-sanal.bin}" >/dev/null
cp flash.bin altin.bin
SK=$PWD/soket; mkdir -p $SK; rm -f $SK/altin.sock
docker rm -f sk-altin >/dev/null 2>&1
docker run -d --name sk-altin --network none --cpus=1 --memory=384m -v "$PWD":/w -v $SK:/s cyd-qemu-kucuk:1 \
  qemu-system-xtensa -nographic -machine esp32 -icount shift=3,sleep=on -accel tcg,tb-size=64 \
  -drive file=/w/altin.bin,if=mtd,format=raw -nic none \
  -serial unix:/s/altin.sock,server,wait=off -monitor none >/dev/null
for i in $(seq 50); do test -S $SK/altin.sock && break; sleep 0.1; done
python3 - <<'P'
import json, sys, time; sys.path.insert(0, '.')
from kopru import SanalKart
k = SanalKart(soket='soket/altin.sock')
assert k.bekle('>>> ', 60), 'REPL gelmedi'
ayar = {'wifi': False, 'usb_kopru': True, 'ble': False, 'splash': False, 'hostname': 'sanal'}
k.repl("f=open('config.json','w');f.write(%r);f.close()" % json.dumps(ayar),
       "f=open('main.py','w');f.write('import cyd_main\\n');f.close()",
       "import os;os.sync() if hasattr(os,'sync') else None;print(os.listdir('/'))")
print('altin hazir:', k.konsol[-2])
P
sleep 2
docker rm -f sk-altin >/dev/null
ls -l altin.bin
