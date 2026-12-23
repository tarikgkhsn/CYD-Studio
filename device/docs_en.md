<!-- Lives on the board; shown by the panel's Docs button when the language
     is EN (/api/docs?dil=en). Turkish original: docs.md. -->

# CYD Studio — on-board handbook

**What is this?** A small operating system for single-board micro PCs (ESP32
"CYD", NodeMCU ESP8266, an OLED ESP32): you write `.py` in the browser, press
**Run**, the project runs on the board — logs, run modes, a watchdog, per-project
web pages and a per-board feature map are all built in. **No C++ builds** — the
firmware is compiled by the developer, the user only writes Python.

**Panel:** http://192.168.0.217/ (CYD) · http://192.168.0.215/ (NodeMCU) ·
**Source:** the repo folder (`CYD-Studio/`) · Overview: `README.md`

Every number below was **measured** on the board, not guessed (10 Sep 2026).

---

## 1. First 30 seconds

```powershell
cd CYD-Studio
python tools\bootlog.py COM3 20        # reset and watch the boot log
curl http://192.168.0.217/api/status   # is the panel up?
```

If the panel does not answer the board is off, in solo mode, crashed at boot,
or `mpremote` left it at the REPL (RTS reset: `deploy.py --reset`).

---

## 2. Deploy — how code gets there

Shared core in `device/`, board layer in `boards/<name>/cyd.py` (+ drivers).
**On both boards the core is frozen into the firmware:** it runs from flash and
never enters RAM. A same-named `.py` on the filesystem **shadows** the frozen
copy and eats RAM — a core change means a rebuild.

```powershell
# CYD (ESP32) - builds in WSL, ~3 min
python tools\frozen_esp32_build.py [--heap 96]
python tools\flash.py COM3 firmware\micropython-esp32-cydstudio.bin --koru   # keeps FS, BOOT held
python tools\deploy.py --board cyd --port COM3 --frozen --samples --reset    # removes shadows

# NodeMCU (ESP8266) - auto reset, no button
python tools\frozen_esp8266_build.py
python tools\flash_esp8266.py COM3 --koru
python tools\deploy_mpy.py --board nodemcu --port COM3 --frozen --samples --reset
```

Never deploy without `--frozen`: it writes the core to the FS. For a quick
single-file experiment `mpremote fs cp x.py :x.py` (a shadow) is fine, but
measurements are misleading in that state; clean up with `--frozen` afterwards.

**Writing files:** PowerShell `Set-Content -Encoding utf8` adds a BOM →
MicroPython `NameError`. Write with Python: `open(p,'w',encoding='utf-8',newline='\n')`.

---

## 3. Flashing — the most critical fact about the CYD

The CYD's auto-reset circuit cannot drive IO0: **hold BOOT → tap RESET → keep
BOOT held until told "written"**; esptool with `--before no-reset --after
no-reset --baud 115200` (flash.py does this).

- If the port drops mid-write (`No more data to read`) the board **stays in
  download mode**: no need to hold the button again, just rerun
  `flash.py --koru` immediately.
- If a reset after writing still shows `boot:0x3 DOWNLOAD_BOOT`, BOOT is still
  pressed.
- Rollback: `flash.py COM3 firmware\micropython-esp32.bin --koru` (stock
  v1.28.0) + `deploy.py --board cyd --samples` (without `--frozen`).

NodeMCU: `flash_esp8266.py` resets automatically; leave it alone ~10 s after
flashing (LittleFS format).

---

## 4. The memory reality

The ESP32 has two pockets: the **Python heap** (project data) and **internal
DRAM** (Wi-Fi, sockets, thread stacks, BLE/TLS). `gc.mem_free()` can look
generous while a thread cannot be created. Measure with the panel's system box
or `cyd.dram()`.

| CYD | Stock v1.28.0 | **CYD Studio firmware** |
|---|---|---|
| Internal DRAM free, panel up | 27.8 KB | **55 KB** |
| Python heap free | 80 / 137 (auto-grows, swallows DRAM) | 75 / 94 (**fixed 96 KB**) |
| Concurrent projects | 1 (2nd: `can't create thread`) | 10 light (8 normal + 2 threads), 8 of 1.5 KB |

What the firmware changed: 12 core modules frozen into flash; the heap is fixed
(auto-doubling dropped DRAM from 76 to 12 KB); smaller lwIP/Wi-Fi buffers
(`sdkconfig.free_ram`); live log ring 250→100 lines (250 lines held 20.7 KB
and fragmented the heap); server socket timeout 5 s.

Thread stacks come **out of internal DRAM**: 10–15 KB per project. A project
drawing on the display takes 25–33 KB of heap (returned on stop). No leak (same
project started/stopped 4× → 65.7/65.7/65.9/65.8 KB).

**BLE / HTTPS:** not in normal mode — in **Solo** (needs 33 / 45 KB of
contiguous DRAM).

---

## 5. Run modes — the N / T / S chip on each row

Click to cycle; saved per file (`config.json` `modlar`). Default **N**.
The selected file's bar: **Save · N|T|S · Run/Stop (one button) · Delete** — it
turns into Stop while running, "Start solo" when S is selected. No separate
Solo/Stop buttons.

| Mode | How | Heap | Internal DRAM | For |
|---|---|---|---|---|
| **N Normal** | asyncio task on one shared thread | 2–15 KB | **0** (shared worker 17 KB once) | LEDs, sensors, small pages — most things |
| **T Thread** | own thread, sliced by the GIL | same | 10–15 KB | display drawing, loops without sleep, heavy compute |
| **S Solo** | panel off, board reboots, single project | all | all | BLE, HTTPS |

In normal mode the script is wrapped line by line into an `async def`
(`cyd.sleep` → `await`), streamed to a temp file and compiled from the file with
`execfile` (the source never sits in the heap as a string). If a sleep call is
inside a `def`, the transform does not apply → the project **opens as T by
itself** and the log says why.

**Truly side by side?** A project trying to loop every 10 ms; longest gap
between turns: alone 21 ms; + 4 normal projects 352 ms (isolated spikes: flash
log writes); + a display-drawing normal project **973 ms**; + a thread that never
yields the CPU **3.4 s**; same load with the project in T: **37 ms**. Rule:
display drawing and heavy compute → T.

**MQTT: `cyd.mqtt(...)`.** No separate import; the client is in the
firmware. TLS by default (port 8883). `m = cyd.mqtt('server', kullanici=...,
sifre=..., ca=CA_DER)`, `m.publish('home/kitchen/temp', 23.5)` (number, text,
bytes, dict → JSON; `kalici=True` retains), `m.subscribe('home/+/light', fn)`
(`fn(topic, message)`, `+` and `#` wildcards). Turkish names work too
(`yayinla`, `dinle`). Messages are handled during `cyd.sleep()`; no thread of
its own. Reconnects with growing back-off and resubscribes; the server may be
a list (next one on failure). Closed when the project stops. Connection
messages go to the project's log (`[mqtt] ...`). Without `ca=` the link is
encrypted but the server identity is not checked. Empty server → `config.json`:
`mqtt_sunucu`, `mqtt_port`, `mqtt_kullanici`, `mqtt_sifre`, `mqtt_tls`.

**Notifications, measurements, settings.** With the board linked to My
devices: `cyd.bildir('The door opened')` notifies your account (browser/phone,
e-mail if you like; at most once every 10 s per project);
`cyd.kaydet('temperature', t)` sends per-minute summaries charted on the site
(30 days); `A = cyd.ayarlar({'limit': 25, 'colour': ['red', 'green']})`
becomes a form on the panel (⚙ Settings in the editor) and the site; saved
values override the defaults (`/ayarlar.json`). With the cloud off,
bildir/kaydet keep nothing. A project that stops with an error notifies too
(Settings → Device → Notify when a project stops). `cyd.olcum('Kitchen OLED',
'temperature')` reads another board's latest measurement on the same account
(arrives every minute, `None` at first, at most 8). Schedules, rules and the
RAM warning run on the site and cost no board RAM. On Run, the panel scans the
code for GPIO conflicts and an estimated RAM need and asks.

**Home Assistant.** Settings → Home Assistant: the address of the MQTT broker
at home. The board shows up through MQTT discovery: every project a switch,
every `cyd.kaydet` name a sensor, RAM/uptime/signal diagnostics. When off the
module is not loaded; when on ~5 KB of RAM.
Measured (CYD, panel + shell up): a TLS connection holds ~5 KB internal DRAM,
handshake 1.5 s, 10 min without a drop, DRAM flat; came back on its own after
a broker restart. Sample: `ornek_mqtt.py`.

**Clock:** set from NTP once WiFi connects (UTC). TLS certificate checks look
at the date; a clock stuck in 2000 rejects even a valid certificate. Turn off
with `ntp: false` in `config.json`.

**Buttons / input: interrupts, not polling.** `b = cyd.buton(22)` (pin ↔ GND),
in the loop `if b.basildi():`. 50 simulated presses next to a display project +
a heavy thread: polling 5/50, **interrupt 50/50**. The IRQ is released when the
project ends.

**Stopping:** a project that checks `should_stop()` exits within 3 s; a normal
task that ignores it is cancelled (`finally` runs); a project that never
`await`s locks the shared worker → the board resets after 5 s (the panel keeps
answering meanwhile). After Stop the first `sleep` returns `False` (do your
cleanup); sleeping again ends the project there, so `while True: ... time.sleep(1)`
stops too. Threads behave the same; only a loop that never sleeps cannot be
stopped: reset if it is the only one running, otherwise flagged "stuck" with
a force button.

ESP8266: N = a task in the server's asyncio loop (no threads, no T chip), S
available. Measured (10 Sep 2026): 3 normal projects side by side, heap 19 → 9 KB
(2.5–5 KB each), panel max 0.69 s; test_beraber 10/10, test_kesici 13/13.
Practical limit 3 projects (24 KB heap; the panel shows "Projects at once: 3").
If a sleep is inside a `def`, the old inline path (single project) is used. The
lite panel has Stop all too.

---

## 6. Writing a project

```python
import cyd
d = cyd.display()                  # display (lazy)
while not cyd.should_stop():       # MANDATORY: honour Stop
    ...
    cyd.sleep(0.1)                 # interruptible wait
```

`print()` streams to the panel and the persistent log. `should_stop()` is also
injected as a global.

| `cyd.` | |
|---|---|
| `display(rot=None,bgr=None)` · `touch()` · `set_display()` | display, touch |
| `led(r,g,b)` · `led_off()` · `light()` · `beep(f,ms)` | on-board RGB LED, LDR (0–4095, high=dark), speaker |
| `buton(pin, fn=None, aktif=0, sekme_ms=40)` | interrupt button: `.basildi()`, `.sayac`, `.basili()` |
| `rota('/path', fn)` · `rota_sil()` · `rotalar()` | the project's web page **on the main port**: `fn(req)` → str=html, dict=json; `req['sorgu']` = query |
| `sleep(s)` · `should_stop()` · `job_name()` | |
| `dram()` · `wifi()` · `mount_sd()` | free internal DRAM; connected STA; SD → `/sd` |
| `claim_display()` | display ownership; a second drawer gets a log warning |

**Don'ts:** a second HTTP server (use `cyd.rota` — a second socket drained DRAM
and froze the panel); `wlan.active(False)`; `machine.reset()`; endless loops
without sleep (in N they stall the neighbours, in T Stop resets the board).

Samples in `/projects`: `buton_ornek.py`, `yuk_kontrol.py` (the `/yuk` page),
`gece_lambasi.py`, `hareket_led.py`, `sicaklik_led.py`, `kopru_uart.py` …

**Storage (Settings → Storage):** Automatic (SD when present) | Always flash |
Always SD; move projects flash ↔ SD (copies, verifies, deletes the source; not
while a project runs). Live switch, no reset. With no card the 'sd' setting
falls back to flash and logs it. Hidden on boards without an SD slot.

**Screen shell (CYD only):** the board's own screen is a small desktop:
Projects (▶/■, N/T/S chip, ★ run at boot), Tasks, Settings (brightness, screen
sleep, touch click, rotation, CPU, reboot), Network, System, Log, Workshop,
Sleep (turns the screen off now; a touch wakes it).
**Workshop (on screen):** search the cyd.nuvaka.com Workshop (on-screen
keyboard), sort by new/popular/downloads, **filter** by board type and category, open a project,
**Download** or **Download+run**. Asks before overwriting a file of the same
name. HTTPS with certificate verification (root certificates are in the
firmware), clock from NTP. Measured: search ~2.7 s, 1.7 KB file ~3 s; ~8 KB DRAM
during the request, released afterwards.

**BOOT button = home.** No thread of its own; it hooks the server's idle turn
(idle cost: one pin read). When your project calls `cyd.display()` /
`cyd.touch()` the shell steps aside and stops reading touch; the home screen
returns when the project ends. BOOT stops the project holding the screen,
background projects keep running. With the boot screen off (`splash: false`)
the shell does not start either.
Brightness **oto** follows the light sensor (LDR, GPIO34) every 3 s. Settings page 2: **Storage**
(auto/flash/SD), **Move projects**, **Web panel** on/off (closes the socket,
frees DRAM; screen and USB bridge keep working), **WiFi** on/off.

**Boot (★) rules**, applied by both the panel and the screen, which ask what
to do on a conflict: a solo project runs **alone** at boot (no other ★ while
it is starred); at most **2 thread** projects at boot (CYD; no threads on
ESP8266); a starred solo project boots straight into solo.

**Safe boot** (recover from a hanging ★ project without reinstalling): press
BOOT while the screen says so (2 s) during boot; press BOOT while a solo
project runs to come back with the panel; 3 boots in a row that do not run
20 s healthy start in safe mode by themselves.

This
board's touch panel reads with swapped, inverted axes; the shell corrects it.
If another CYD revision is off, set `dokunma_degis`, `dokunma_ters_x`,
`dokunma_ters_y` (true/false) in `config.json`.

---

## 7. Network

Static IP `192.168.0.217/24`; fallback AP **CYD-Studio** / `cyd12345` →
`192.168.4.1`. Normal mode: `http` ✅, `https` ✅ (dynamic TLS buffers, with the panel up), raw sockets ✅,
NTP ✅, BLE in Solo. Large uploads: `requests` buffers the body in RAM — send
in chunks over a raw socket (`ornek_sunucuya_yukle.py`, 9690 B verified with
22 KB DRAM). Not available: camera module, WireGuard, Node.js/C#.

When several access points broadcast the same network name (mesh, repeater)
the board scans and joins the **strongest**. A WiFi watchdog checks every 5 s:
it reconnects after a drop; if the link looks up but no traffic passes (NTP/DNS
fail 3 times in a row) it marks that access point bad and moves to the next.
Network events go straight to `/logs/ag.log` with timestamps (panel → Log → ag).

---

## 8. HTTP API

| Endpoint | Purpose |
|---|---|
| `GET /api/status` | jobs (with `mod`), `sys` (heap/DRAM/flash/rssi), `net`, `autostart`, `rotalar` |
| `GET /api/list` | files + `modlar` |
| `GET /api/log?since=N[&source=]` · `POST /api/log/clear` | live log (100-line ring) |
| `GET /api/log/file?name=` · `/api/log/files` · `POST /api/log/file/clear` | persistent log (8 KB/project) |
| `GET /api/file?name=` · `POST /api/save?name=` · `delete` · `rename` | |
| `POST /api/run?name=[&mod=]` · `stop` · `stopall` | |
| `POST /api/mod?name=&mod=normal\|thread\|solo` | the file's persistent mode |
| `POST /api/solo?name=&wifi=0\|1` · `POST /api/autostart?name=&on=` | |
| `GET /api/rotalar` · `GET /<route>` | project pages |
| `GET/POST /api/wifi` · `GET /api/scan` · `POST /api/reset` · `force` · `eval` | |
| `GET/POST /api/depolama[?mod=]` · `POST /api/tasi?hedef=sd\|flash` | projects on flash or SD; moving |
| `GET /api/caps` · `GET /api/docs[?dil=en]` | feature map; this document |

---

## 9. Known traps

- Display orientation is `rotation=0`, `bgr=False`, 320×240 (verified — leave
  it). MISO is wired and readback works, but it is noisy at 8 MHz: use 4 MHz
  and a majority of 3 reads.
- Module name ≠ folder name (`projects.py` + `/projects` clashed → `store.py`).
- SD only on VSPI (slot 3); slot 2 is the display's bus, trying it kills the
  display. With no card `os.statvfs('/sd')` falls back to root (false positive).
- `mpremote` leaves the board at the REPL; `--reset` is required.
- The ESP8266 pre-emptor cannot enter a blocking C call (uart.write, big SPI).

---

## 10. File map

On the board: `boot.py main.py index.html docs.md docs_en.md config.json
/projects /logs` (core in firmware: `runtime jobs server store netmgr sysinfo
settings logstore cyd` + drivers).

**The C part (`cmod/`):** the system's core is Python; only the hot path is
in C. `_ekran` (ESP32 firmware) does the ILI9341 drawing: fills, 8x8 text and
scaling, rounded boxes, icons, pixels, lines, images from flash. `ili9341.py`
uses it when present and otherwise (simulator, older image) does the same in
Python; project code does not change. Measured (CYD): 36 chars 165 → 2.9 ms,
rounded box 40 → 2.7 ms, home screen ~105 ms, full-screen fill 36 ms (the
40 MHz SPI ceiling is ~31 ms). The shell's idle turn 0.39 → 0.07 ms. After
changing the C code, `tools/ekran_dogrula.py` reads back what both paths drew
and compares them.

PC `tools/`: `deploy.py` (`--frozen --reset`), `deploy_mpy.py` (ESP8266),
`frozen_esp32_build.py`, `frozen_esp8266_build.py`, `flash.py --koru`,
`flash_esp8266.py`, `bootlog.py`, `run_once.py`, `solo_run.py`,
`ekran_dogrula.py`, `test_beraber.py`, `test_kesici.py`, `test_multi.py`, `upload_server.py`.

---

## 11. Verified state and open items

| | |
|---|---|
| CYD custom firmware (frozen + fixed heap + button) | ✅ 10 Sep 2026 |
| `test_beraber` / `test_kesici` | ✅ 10/10, 13/13 (both boards) |
| 7 projects side by side (N), button IRQ under load | ✅ 50/50 |
| Panel up, shell on: 8N+2T light projects / 8N projects holding 1.5 KB (15 Dec) | ✅ 10 / 8, panel 0 errors |
| Shell off, logs trimmed: 8N+2T projects holding 1.5 KB (15 Dec) | ✅ 10, panel 0 errors |
| ESP8266 frozen, together mode, pre-emptor | ✅ 24.7 KB free |
| Display, touch, BLE (solo), HTTPS (solo), NTP | ✅ |

Open: multiple normal projects on the ESP8266 + N/S chip in the lite panel; SD
card (slot 3) test; the second ESP32 (OLED, broken USB) — once its power problem
is solved it can join the panel as a "proxy" (more projects, not more RAM per
project); a custom build for a camera.
