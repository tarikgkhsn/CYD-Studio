"""Agi kapali sanal kartta (QEMU -nic none) bir projeyi uctan uca dene:
acilis -> ayar + saat -> CYD Studio -> yukle -> calistir -> log + sanal donanim -> durdur.
Kosturucu servisinin cekirdegi; tek basina da calisir:
    python3 seri_dene.py proje.py [saniye] [port]
QEMU onceden calisiyor olmali (UART tcp:127.0.0.1:<port>, bkz. qemu_ac.sh)."""
import json
import sys
import time

from kopru import SanalKart

DENEME_SN = float(sys.argv[2]) if len(sys.argv) > 2 else 10
HEDEF = sys.argv[3] if len(sys.argv) > 3 else '5555'   # port ya da unix soket yolu
AD = sys.argv[1].rsplit('/', 1)[-1]
KOD = open(sys.argv[1], 'rb').read()

t0 = time.time()
k = SanalKart(soket=HEDEF) if '/' in HEDEF else SanalKart(port=int(HEDEF))
# Once sessizce bekle: acilista UART'a erken gelen bayt MicroPython'u
# cokertiyordu (giris tamponu hazir degilken kesme isleyicisi bos isaretci,
# LoadProhibited; olculdu 21 Ara 2026). Istem gorunmezse (acilis yazisi
# baglanmadan gecmis olabilir) ancak o zaman durt.
if not k.bekle('>>> ', 40):
    for _ in range(10):
        k.yaz(b'\r\n')
        if k.bekle('>>> ', 2):
            break
    else:
        print("\n".join(k.konsol[:60]))
        sys.exit('REPL gelmedi')
t_repl = time.time() - t0
# Ag yok: WiFi aranmaz (wifi=false), panel USB koprusunden; saat disaridan
ayar = {'wifi': False, 'usb_kopru': True, 'ble': False, 'splash': False, 'hostname': 'sanal'}
t = time.gmtime()
k.repl("f=open('config.json','w');f.write(%r);f.close()" % json.dumps(ayar),
       "f=open('boot.py','w');f.write('import cyd_boot\\n');f.close()",
       "import machine;machine.RTC().datetime((%d,%d,%d,0,%d,%d,%d,0))" % (t[0], t[1], t[2], t[3], t[4], t[5]))
k.yaz(b"import cyd_main\r\n")
if not k.bekle('=== hazir ===', 60):
    print('\n'.join(k.konsol[-30:]))
    sys.exit('CYD Studio acilmadi')
time.sleep(1)                     # USB koprusu is parcacigi baslasin
t_hazir = time.time() - t0

d, r = k.json('GET', '/api/status')
print('durum:', d, 'ram_bos', r['sys']['ram_free'], 'uptime', r['sys']['uptime'])
print('kaydet:', k.json('POST', '/api/save', 'name=' + AD, KOD))
print('calistir:', k.json('POST', '/api/run', 'name=' + AD))
time.sleep(DENEME_SN)
d, log = k.json('GET', '/api/log', 'since=0')
for satir in log.get('lines', log.get('log', [])):
    if satir[1] in (AD, 'sistem'):
        print('  log', satir)
kod = ('import cyd,json,gc\ngc.collect()\nd=cyd.sanal_durum();d["ram_bos"]=gc.mem_free()\n'
       'd["ekran"]=d["ekran"] and dict(d["ekran"],son=d["ekran"]["son"][-5:])\nraise Exception(json.dumps(d))')
d, r = k.json('POST', '/api/eval', '', kod)
print('sanal donanim:', r.get('error'))
print('durdur:', k.json('POST', '/api/stop', 'name=' + AD))
time.sleep(4)
d, log = k.json('GET', '/api/log', 'since=0')
print('son log:', [x for x in log.get('lines', log.get('log', [])) if x[1] == AD][-2:])
print('sure: REPL %.1f sn, hazir %.1f sn, toplam %.1f sn' % (t_repl, t_hazir, time.time() - t0))
