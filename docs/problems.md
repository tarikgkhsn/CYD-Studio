# CYD Studio — problems we hit and how they were solved

> Türkçe: [sorunlar.md](sorunlar.md)

Problems met on the board: **symptom → cause → fix → how it was verified**.
Measured on the CYD (ESP32-2432S028R) with the CYD Studio MicroPython v1.28.0
firmware (15 Dec 2026).

---

## 1. Display does not start: "SPI host already in use"

**Symptom:** No boot screen; the log says `splash hatasi: SPI host already in use`.

**Cause:** The ESP32 has two usable hardware SPI units (HSPI and VSPI). The
display uses `SPI(1)` = HSPI. The SD card was mounted with
`machine.SDCard(slot=3)`, which on MicroPython v1.28 wants the **same** unit.
Whichever starts first wins: SD first gives the display "SPI host already in
use", display first gives the SD card `ESP_ERR_INVALID_STATE`.

**Fix:** The SD card is now mounted through the `sdcard.py` driver on
**`SPI(2)` = VSPI** (`boards/cyd/cyd.py` → `mount_sd`). Display and SD sit on
separate units and are both on all the time; no taking turns.

**Verified:** With the display up, the SD card mounted, 40 projects listed,
drawing still worked.

---

## 2. Starting two projects at once: "file not found"

**Symptom:** Clicking two projects in quick succession in the panel makes the
second fail with `dosya yok` (file not found); sometimes the panel stalls.

**Cause:** `sdcard.py` had no lock around block reads/writes. A thread-mode
project reads its own file from SD while the server thread runs `os.stat` on
SD; the two SPI transactions interleave halfway, the driver raises
`OSError(5)` (EIO), and the server reports it as "file not found".

**Fix:** `readblocks` / `writeblocks` run one at a time under a lock
(`boards/cyd/sdcard.py`). Boards without threads need no lock and get none.

**Verified:** Two projects started at the same time in thread mode, 5 rounds:
10/10 succeeded.

---

## 3. Touch lands in the wrong place

**Symptom:** Tapping top-left registers bottom-right; after a first fix,
tapping "Settings" opens "Network" or "System"; in portrait the corners land on
the opposite corner.

**Cause:** Three things stacked:
1. The panel's X reads the screen's vertical axis and Y the horizontal one
   (**axes swapped**).
2. Both axes are **inverted**.
3. The touch driver's rotation table does not match the display rotation table
   (which was measured for this board): **rotations 1 and 3 are swapped**.

A top-left / bottom-right corner test cannot reveal item 1: points on that
diagonal land in the same place whether or not the axes are swapped. That is
why the first fix was not enough.

**Fix:** `cyd.touch()` → `swap_xy=True, invert_x=True, invert_y=True`, plus a
display-to-touch rotation table `_DOKUNMA_YON = (0, 3, 2, 1)`. For a different
CYD revision, override in `config.json`: `dokunma_degis`, `dokunma_ters_x`,
`dokunma_ters_y`.

**Verified:** Four corner targets in each of the four rotations (16 points):
error mostly under 10 px, at most 15 px.

---

## 4. The screen shell uses too much RAM

**Symptom:** With the shell running only 37.6 KB of the 96 KB Python heap were
free; on the first try the shell did not start at all (`memory allocation
failed`).

**Cause:** A module frozen into the firmware runs from flash and costs no heap.
A `.py` / `.mpy` copy on the filesystem shadows the frozen one and its code is
loaded into RAM. Measured cost per module from the filesystem: `ili9341`
5.5 KB, `cyd` 7.2 KB, `server` 9.4 KB, `kabuk` 17.7 KB.

**Fix:** Rebuild the firmware with the modules frozen
(`tools/frozen_esp32_build.py` takes every `boards/cyd/*.py`), then delete the
copies from the filesystem.

**Verified:** On the frozen firmware 66.0 KB are free on the running system;
the shell itself costs about 7 KB.

---

## 5. WiFi does not connect: `durum=210`

**Symptom:** `wifi denemesi 1 basarisiz, durum=210`; the board falls back to AP
mode.

**Cause:** In ESP-IDF, 210 means "no access point with compatible security".
The network was close (-48 dBm, WPA2) but the **password in `config.json` was
empty**, so the board tried to join without one.

**Fix:** Enter the password in the panel (Settings → WiFi) or over the serial
port. No code change needed.

**Verified:** `ag: sta  ip: 192.168.0.217`.

---

## 6. The light sensor always reads 0 (automatic brightness)

**Symptom:** `cyd.light()` reads 0 in room light and under a torch; covering it
gives only 30-80.

**Cause:** At 11 dB attenuation the ADC cannot read below about 150 mV, and the
CYD's LDR circuit sits in that range in room light.

**Fix:** `cyd.isik_mv()` reads calibrated millivolts at 0 dB, then switches
back to 11 dB (projects using `cyd.light()` are unaffected). Shell thresholds:
**80 mV or less → 100 %, 125 mV or more → 15 %**, linear in between; one
reading per second with a smooth transition.

**Verified:** Room light 75 mV, covered with a finger about 135 mV. Limit: the
sensor cannot tell room light from a torch (both read 75 mV); it only sees dark
versus light.

---

## 7. The shell crashes in portrait

**Symptom:** `ekran kabugu kapatildi: ValueError: bytes value out of range`.

**Cause:** A centred 2x text did not fit into 240 px, so x became negative,
and the driver could not turn a negative coordinate into bytes.

**Fix:** Centred text shrinks when it does not fit and x never goes negative;
the driver skips characters outside the screen; on an error the shell logs it
and returns to the home screen instead of closing (it closes only after 3
errors in a row).

**Verified:** 12,000 random taps in four rotations in the simulator, no errors.

---

## 8. A hanging boot project kills the panel

**Symptom:** If a project that runs at boot (★) hangs or resets the board, the
panel never comes back and the board needs reinstalling. Especially with a
starred solo project.

**Fix (safe boot):**
- During boot, press BOOT while the screen says "atlamak icin BOOT tusuna bas"
  (2 s).
- While a solo project runs, press BOOT: the board restarts with the panel.
- After 3 boots in a row that do not run 20 s healthy, the board boots safe on
  its own (the counter lives in RTC memory, no flash wear).

Plus boot rules: a solo project runs alone at boot; at most 2 thread projects at
boot (CYD). The panel and the screen ask what to do on a conflict.

**Verified:** 7 boot scenarios and 9 rule tests pass in the simulator.

---

## 9. TLS cannot connect while the panel runs (ENOMEM)

**Symptom:** With the panel, the shell and a normal project running, a TLS
connection fails with `OSError: [Errno 12] ENOMEM`; from the REPL with the
panel stopped it works.

**Cause:** 35 KB of internal DRAM is free but the **largest block is 14 KB**;
mbedTLS's fixed 16 KB incoming record buffer cannot be allocated in one piece.
The clock was also stuck in 2000, so certificate checks would fail as well.

**Fix:** mbedTLS **dynamic buffers** in the firmware (`CONFIG_MBEDTLS_DYNAMIC_BUFFER`,
`DYNAMIC_FREE_CONFIG_DATA`, `DYNAMIC_FREE_CA_CERT`), which require DTLS off
(`CONFIG_MBEDTLS_SSL_PROTO_DTLS=n`; nothing in the project uses it). The
incoming buffer ceiling stays 16 KB so HTTPS servers sending large records keep
working. `netmgr` sets the clock from NTP after WiFi connects.

**Verified:** With the panel and shell up, a TLS MQTT connection held ~5 KB DRAM
(before: ~29 KB and it could not connect), ran 10 min without a drop, and came
back after a broker restart.

## 10. The board drops off the network after a restart (solved)

**Symptom:** After flashing or a restart with `tools/bootlog.py` (1-2 of 3
tries) the panel does not come up, no ping, and no fallback AP. It does not
recover by itself.

**Cause:** Not the serial port. Three access points at home broadcast the same
network name, and the board joined whichever it found first. On the far
repeater (-67 dBm, channel 11) WiFi showed "connected" and an IP, but no traffic
passed (NTP -202, no DNS). To find this, a log that writes network events with
timestamps straight to flash (`/logs/ag.log`) was added, so the state could be
read once the board came back.

**Fix:** `netmgr` scans before connecting and joins the strongest access point
(BSSID). A WiFi watchdog checks every 5 s: it reconnects after a drop, and if
the link looks up but NTP/DNS fail 3 times in a row it marks that access point
bad and moves to the next. Verified: 6 restarts in a row, the panel came up
every time, always on the strongest access point.

---

## Hardware and development setup

- **USB keeps disconnecting** (`device not accepting address, error -71`): the
  CH340 chip's supply drops for a moment. **Inserting an SD card while the
  board is powered** can draw enough current to drop USB; remove power before
  changing the card. A weak USB cable or port gives the same symptom.
- **SD card not found** (`no SD card`): the card is not seated. With the
  `sd` setting and no card, projects fall back to internal flash and 0 projects
  show; the files are still on the card, not lost.
- **Serial port permission lost on every plug-in** (Linux): the user is not in
  the `uucp` group. The lasting fix is a udev rule whose file number is **below
  73** (otherwise the `uaccess` tag is processed too late):
  ```bash
  echo 'SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-cyd.rules
  sudo udevadm control --reload && sudo udevadm trigger --action=add --subsystem-match=tty
  ```
- **No buttons needed to flash:** esptool's automatic reset puts this board
  into download mode:
  `esptool --before default-reset --after hard-reset write-flash -z 0x1000 <bin>`.
  The filesystem (projects, `config.json`, logs) is kept.
