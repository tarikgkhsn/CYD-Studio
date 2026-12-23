# sysinfo.py - everything the dashboard shows about the board itself.
import gc
import os
import sys
import time
import machine
import network

try:
    from runtime import ACILIS_MS as _BOOT_MS   # modul yeniden yuklense de dogru
except ImportError:
    _BOOT_MS = time.ticks_ms()

def acilis_nedeni():
    """Son resetin sebebi. Sayilar porta gore degisir (ESP32'de 1-5, ESP8266'da
    0 guc, 4 yazilim, 5 uyku, 6 harici): adlariyla karsilastir."""
    n = machine.reset_cause()
    for ad, yazi in (('PWRON_RESET', 'guc verildi'),
                     ('HARD_RESET', 'reset (dugme/yazilim)'),
                     ('WDT_RESET', 'watchdog (kilitlenme)'),
                     ('DEEPSLEEP_RESET', 'derin uykudan'),
                     ('SOFT_RESET', 'yumusak reset')):
        if getattr(machine, ad, None) == n:
            return yazi
    # ESP8266'nin adsiz iki sebebi
    return {2: 'cokme', 3: 'yazilim watchdog'}.get(n, str(n))


def _fs(path):
    try:
        st = os.statvfs(path)
        block = st[0]
        total = block * st[2]
        free = block * st[3]
        return {'total': total, 'free': free, 'used': total - free}
    except (OSError, AttributeError):
        return None


_onbellek = {}


def _yavas(ad, sure_ms, f):
    """Yavas degerleri bir sure onbellekte tut. Olculdu (CYD): flash (/)
    statvfs ~110 ms (littlefs bloklari sayar); kabugun Sistem ekrani ve web
    paneli bunlari birkac saniyede bir soruyor, her seferinde ekran donuyordu."""
    simdi = time.ticks_ms()
    k = _onbellek.get(ad)
    if k is None or time.ticks_diff(simdi, k[1]) > sure_ms:
        k = _onbellek[ad] = (f(), simdi)
    return k[0]


def _sicaklik():
    try:
        import esp32
        return esp32.mcu_temperature()
    except Exception:
        return None


def _mac():
    try:
        from binascii import hexlify
        raw = network.WLAN(network.STA_IF).config('mac')
        return hexlify(raw, ':').decode().upper()
    except Exception:
        return ''


_son_gc = 0


def collect(deep=False, sd_mounted=False):
    """`sd_mounted` must come from the code that did the mounting: statvfs
    on an unmounted /sd quietly falls back to the root filesystem, which
    would otherwise report a card that is not there."""
    # MicroPython copu hemen silmez, yigin dolunca toplar: collect'siz
    # mem_free testere disi cizer (44 -> 2x KB -> 37 KB, gercek sizinti
    # degil). Gercek bos alani gostermek icin once topla; en cok 1,5 sn'de
    # bir (96 KB yiginda ~10-20 ms), boylece sik yoklama isi yemez.
    global _son_gc
    simdi = time.ticks_ms()
    if deep or time.ticks_diff(simdi, _son_gc) > 1500:
        gc.collect()
        _son_gc = simdi
    free = gc.mem_free()
    alloc = gc.mem_alloc()

    d = {
        'ram_free': free,
        'ram_used': alloc,
        'ram_total': free + alloc,
        'freq': machine.freq(),
        'uptime': time.ticks_diff(time.ticks_ms(), _BOOT_MS) // 1000,
        'flash': _yavas('flash', 60000, lambda: _fs('/')),
        'sd': _yavas('sd', 60000, lambda: _fs('/sd')) if sd_mounted else None,
        'mpy': sys.version,
        'platform': sys.platform,
        'mac': _yavas('mac', 3600000, _mac),
    }

    try:
        d['reset_cause'] = acilis_nedeni()
    except Exception:
        d['reset_cause'] = ''

    try:
        import esp
        d['flash_size'] = esp.flash_size()
    except Exception:
        d['flash_size'] = 0

    d['temp'] = _yavas('sicaklik', 10000, _sicaklik)

    # Internal DRAM - this, not the MicroPython heap, is what limits how
    # many project threads can exist at once.
    d['idf'] = None
    try:
        import esp32
        regions = esp32.idf_heap_info(esp32.HEAP_DATA)
        total = sum(r[0] for r in regions)
        free = sum(r[1] for r in regions)
        if total:
            d['idf'] = {'total': total, 'free': free, 'used': total - free}
    except Exception:
        pass

    try:
        wlan = network.WLAN(network.STA_IF)
        if wlan.active() and wlan.isconnected():
            d['rssi'] = wlan.status('rssi')
        else:
            d['rssi'] = None
    except Exception:
        d['rssi'] = None

    return d
