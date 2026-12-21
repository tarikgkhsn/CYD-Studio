# settings.py - tiny JSON-backed config store on the internal flash.
import json

PATH = '/config.json'

# Ayar duzeninin surumu. Kurallar (20 Ara 2026, kurulum sayfasinda eski surum
# secilebildigi icin): var olan bir anahtarin anlami ya da tipi DEGISMEZ,
# yalniz yeni anahtar eklenir; eski firmware bilmedigi anahtari gormez. Bir
# anahtar gercekten degismek zorundaysa CFG_SURUM artar ve _GOC'a eski
# surumden yenisine ceviren bir adim eklenir (acilista bir kez calisir).
# Kurulum sayfasi paketteki cfg_surum'u kartinkiyle karsilastirir: kart daha
# yeni ayarla eski surume donuyorsa kullaniciya sorar.
CFG_SURUM = 1
_GOC = {
    # 1: lambda c: c.update(yeni_ad=c.pop('eski_ad', ...)),   # 1 -> 2
}

DEFAULTS = {
    'ssid': '',
    'password': '',
    'ap_ssid': 'CYD-Studio',
    'ap_password': 'cyd12345',
    'autostart': [],        # project file names to run at boot
    'splash': True,         # draw the boot screen, or leave the panel free
    'rotation': 0,          # 0/2 landscape (native), 1/3 portrait
    # This panel showed NAVY as red with the BGR bit set, so it wants RGB.
    'bgr': False,
    # One-shot: boot without the web server so a project gets the ~59 KB of
    # internal DRAM the listening socket would take (BLE and TLS need it).
    # main.py clears this before doing anything else, so a reset always
    # brings the panel back.
    'solo_once': False,
    'solo_wifi': True,      # in solo mode, keep Wi-Fi up? off frees ~44 KB
    # Solo'da calisacak proje. Ayri tutuluyor: "Calistir" bir projeyi
    # kalici olarak acilis listesine yazmamali - autostart kullanicinin
    # bilerek yildizladigi seyler icin.
    'solo_proje': '',
    # Projeler nerede dursun: 'otomatik' (SD takiliysa SD, yoksa flash),
    # 'flash' (SD taksan da dahili flash), 'sd' (SD sart; yoksa flash'a duser
    # ve loga yazar). Tasima: POST /api/tasi?hedef=sd|flash[&names=a,b]
    'depolama': 'otomatik',
    # Wi-Fi transmit power in dBm. None keeps the default (highest). On a
    # weakly powered board the radio's current spike browns the chip out;
    # around 11 dBm cuts that noticeably at some cost in range.
    'txpower': None,
    'cpu_freq': 240,        # MHz. 80 belirgin akim tasarrufu saglar.
    'internetsiz': False,   # agda internet yok (NTP/DNS sinamasi baglantiyi koparmasin)
    'panel_bekci_sn': 20,   # panel bu kadar sn cevapsizsa projeler durur (sanal kart: 90)
    'wifi_pm': False,       # modem power save - ortalama akimi dusurur
    # Zayif beslemede son care: brownout korumasini kapatir. RISK: gerilim
    # gercekten cokerse temiz reset yerine flash bozulabilir.
    'disable_bod': False,
    # Bluetooth (BLE). Kapaliyken acilista ayirdigi dahili RAM (~30 KB)
    # geri verilir ve Python'a eklenir; acmak yeniden baslatma ister.
    'ble': False,
    'hostname': 'cyd',
    # Cihazlarim / uzaktan kontrol (cyd.nuvaka.com). Kapaliyken bulut modulu
    # hic yuklenmez. Anahtar esleme ile gelir (panel > Ayarlar > Bulut).
    'bulut': False,
    'bulut_id': '',
    'bulut_anahtar': '',
    'bulut_ws': '',
    # proje hata verip durunca hesaba bildirim (bulut bagliyken)
    'bildir_coku': True,
    # Home Assistant (yerel MQTT broker'i, MQTT discovery). Kapaliyken ha
    # modulu hic yuklenmez.
    'ha': False,
    'ha_sunucu': '',
    'ha_port': 1883,
    'ha_kullanici': '',
    'ha_sifre': '',
    # static addressing - leave 'ip' empty to fall back to DHCP
    'ip': '',
    'netmask': '255.255.255.0',
    'gateway': '',
    'dns': '',
}

_cache = None


def load():
    global _cache
    if _cache is None:
        cfg = dict(DEFAULTS)
        try:
            with open(PATH) as f:
                cfg.update(json.load(f))
        except (OSError, ValueError):
            pass
        v = cfg.get('cfg_surum') or 1
        while v < CFG_SURUM:
            try:
                _GOC[v](cfg)
            except Exception as e:
                print('ayar cevirme %d -> %d: %s' % (v, v + 1, e))
            v += 1
        cfg['cfg_surum'] = max(v, CFG_SURUM)   # daha yeniyse (eskiye donus) oldugu gibi
        _cache = cfg
    return _cache


def save(**kw):
    cfg = load()
    cfg.update(kw)
    with open(PATH, 'w') as f:
        json.dump(cfg, f)
    return cfg


def get(key, default=None):
    return load().get(key, DEFAULTS.get(key, default))


def autostart_list():
    """Stored as a list; tolerate the old single-string format."""
    v = get('autostart')
    if isinstance(v, str):
        return [v] if v else []
    return list(v or [])
