// _halka mantiginin C surumu: Rust'in ESP8266 (Xtensa LX106) destegi zayif,
// NodeMCU bunu derler. ESP32 Rust'i (rust/halka, libcyd_halka.a) kullanir.
// Arena duzeni, kayit bicimi ve C ABI rust/halka/src/lib.rs ile birebir ayni;
// Iki surum 240 000 rastgele islemde (bozulma dahil) bayt bayt ayni (20 Ara 2026).
//
// Arena (kucuk uclu): 0..4 "HLK1" | 4..8 bas | 8..12 dolu | 12..16 sira |
// 16..20 adet | 20.. veri (halka). Kayit: sira u32 | kaynak_uz u8 |
// metin_uz u16 | kaynak | metin. Her okuma sinir denetimli: bozuk uzunluk
// okunursa arena sifirlanir, tasma olmaz.
#include <stdint.h>
#include <stddef.h>
#include <string.h>

// ESP8266: kullanici C modulleri varsayilan olarak IRAM'e (32 KB, dolu) gider;
// bu kod sicak yol degil, flash'tan (irom) calisir.
// (ESP8266 = Xtensa LX106, call0 ABI; ESP32 windowed ABI kullanir.)
#if defined(__XTENSA__) && defined(__XTENSA_CALL0_ABI__)
#define H_FLASH __attribute__((section(".irom0.text")))
#else
#define H_FLASH
#endif

#define H_BAS 20
#define H_KAYIT 7
#define H_KAYNAK_EN 40
#define H_METIN_EN 320

typedef void (*halka_geri_t)(void *ctx, uint32_t sira, const uint8_t *k, size_t kn, const uint8_t *m, size_t mn);

H_FLASH static uint32_t u32_oku(const uint8_t *a, size_t i) {
    return (uint32_t)a[i] | ((uint32_t)a[i + 1] << 8) | ((uint32_t)a[i + 2] << 16) | ((uint32_t)a[i + 3] << 24);
}
H_FLASH static void u32_yaz(uint8_t *a, size_t i, uint32_t v) {
    a[i] = v; a[i + 1] = v >> 8; a[i + 2] = v >> 16; a[i + 3] = v >> 24;
}

H_FLASH static size_t kisalt(const uint8_t *s, size_t uz, size_t n) {
    if (uz <= n) {
        return uz;
    }
    size_t k = n;
    while (k > 0 && (s[k] & 0xC0) == 0x80) {
        k--;
    }
    return k;
}

#define KAP(n) ((n) - H_BAS)
#define BASI(a) ((size_t)u32_oku(a, 4))
#define DOLU(a) ((size_t)u32_oku(a, 8))
#define SIRA(a) u32_oku(a, 12)
#define ADET(a) u32_oku(a, 16)

H_FLASH static void sifirla(uint8_t *a) {
    uint32_t sira = memcmp(a, "HLK1", 4) == 0 ? u32_oku(a, 12) : 0;
    memcpy(a, "HLK1", 4);
    memset(a + 4, 0, H_BAS - 4);
    u32_yaz(a, 12, sira);
}

// Arenayi ac: kucukse 0, gecersiz baslikta sifirlar. Rust Halka::ac ile ayni.
H_FLASH static int ac(uint8_t *a, size_t n) {
    if (a == NULL || n < H_BAS + H_KAYIT + H_KAYNAK_EN + H_METIN_EN) {
        return 0;
    }
    size_t kap = KAP(n);
    if (memcmp(a, "HLK1", 4) != 0 || BASI(a) >= kap || DOLU(a) > kap
        || (uint64_t)ADET(a) * H_KAYIT > DOLU(a)) {
        sifirla(a);
    }
    return 1;
}

H_FLASH static void oku_halka(const uint8_t *a, size_t n, size_t yer, uint8_t *hedef, size_t uz) {
    size_t kap = KAP(n);
    const uint8_t *veri = a + H_BAS;
    size_t ilk = uz < kap - yer ? uz : kap - yer;
    memcpy(hedef, veri + yer, ilk);
    memcpy(hedef + ilk, veri, uz - ilk);
}

H_FLASH static void yaz_halka(uint8_t *a, size_t n, size_t yer, const uint8_t *kaynak, size_t uz) {
    size_t kap = KAP(n);
    size_t ilk = uz < kap - yer ? uz : kap - yer;
    memcpy(a + H_BAS + yer, kaynak, ilk);
    memcpy(a + H_BAS, kaynak + ilk, uz - ilk);
}

// Kayit basligi: gecerliyse 1 ve alanlar, bozuk uzunlukta 0.
H_FLASH static int baslik(const uint8_t *a, size_t n, size_t yer, uint32_t *sira, size_t *ku, size_t *mu) {
    uint8_t b[H_KAYIT];
    oku_halka(a, n, yer, b, H_KAYIT);
    *ku = b[4];
    *mu = (size_t)b[5] | ((size_t)b[6] << 8);
    if (*ku > H_KAYNAK_EN || *mu > H_METIN_EN) {
        return 0;
    }
    *sira = u32_oku(b, 0);
    return 1;
}

H_FLASH static int dogrula(uint8_t *a, size_t n) {
    size_t kap = KAP(n), yer = BASI(a), toplam = 0;
    uint32_t adet = ADET(a);
    for (uint32_t i = 0; i < adet; i++) {
        uint32_t s;
        size_t ku, mu;
        if (!baslik(a, n, yer, &s, &ku, &mu)) {
            sifirla(a);
            return 0;
        }
        size_t k = H_KAYIT + ku + mu;
        toplam += k;
        if (toplam > DOLU(a)) {
            sifirla(a);
            return 0;
        }
        yer = (yer + k) % kap;
    }
    if (toplam != DOLU(a)) {
        sifirla(a);
        return 0;
    }
    return 1;
}

H_FLASH static void dusur(uint8_t *a, size_t n) {
    if (ADET(a) == 0) {
        return;
    }
    uint32_t s;
    size_t ku, mu;
    if (!baslik(a, n, BASI(a), &s, &ku, &mu) || H_KAYIT + ku + mu > DOLU(a)) {
        sifirla(a);
        return;
    }
    size_t k = H_KAYIT + ku + mu;
    size_t yeni = (BASI(a) + k) % KAP(n);
    uint32_t adet = ADET(a) - 1;
    u32_yaz(a, 4, adet == 0 ? 0 : (uint32_t)yeni);
    u32_yaz(a, 8, (uint32_t)(DOLU(a) - k));
    u32_yaz(a, 16, adet);
}

H_FLASH int32_t halka_ac(uint8_t *a, size_t n) {
    if (!ac(a, n)) {
        return -1;
    }
    return dogrula(a, n) ? 0 : 1;
}

H_FLASH uint32_t halka_ekle(uint8_t *a, size_t n, const uint8_t *k, size_t kn, const uint8_t *m, size_t mn) {
    if (!ac(a, n)) {
        return 0;
    }
    if (k == NULL) {
        kn = 0;
    }
    if (m == NULL) {
        mn = 0;
    }
    kn = kisalt(k, kn, H_KAYNAK_EN);
    mn = kisalt(m, mn, H_METIN_EN);
    size_t kap = KAP(n), uz = H_KAYIT + kn + mn;
    while (kap - DOLU(a) < uz) {
        if (ADET(a) == 0) {
            sifirla(a);
            break;
        }
        dusur(a, n);
    }
    uint32_t sira = SIRA(a) + 1;
    uint8_t b[H_KAYIT];
    u32_yaz(b, 0, sira);
    b[4] = (uint8_t)kn;
    b[5] = (uint8_t)mn;
    b[6] = (uint8_t)(mn >> 8);
    size_t kuyruk = (BASI(a) + DOLU(a)) % kap;
    yaz_halka(a, n, kuyruk, b, H_KAYIT);
    yaz_halka(a, n, (kuyruk + H_KAYIT) % kap, k, kn);
    yaz_halka(a, n, (kuyruk + H_KAYIT + kn) % kap, m, mn);
    u32_yaz(a, 8, (uint32_t)(DOLU(a) + uz));
    u32_yaz(a, 12, sira);
    u32_yaz(a, 16, ADET(a) + 1);
    return sira;
}

H_FLASH void halka_temizle(uint8_t *a, size_t n) {
    if (ac(a, n)) {
        sifirla(a);
    }
}

H_FLASH uint32_t halka_durum(uint8_t *a, size_t n, uint32_t *adet) {
    if (!ac(a, n)) {
        return 0;
    }
    if (adet) {
        *adet = ADET(a);
    }
    return SIRA(a);
}

H_FLASH int32_t halka_sira_ata(uint8_t *a, size_t n, uint32_t sira) {
    if (!ac(a, n) || ADET(a) != 0) {
        return -1;
    }
    u32_yaz(a, 12, sira);
    return 0;
}

H_FLASH uint32_t halka_gez(uint8_t *a, size_t n, uint32_t sonra, halka_geri_t geri, void *ctx) {
    if (!ac(a, n)) {
        return 0;
    }
    uint8_t t[H_KAYIT + H_KAYNAK_EN + H_METIN_EN];
    size_t yer = BASI(a), kap = KAP(n);
    uint32_t adet = ADET(a);
    for (uint32_t i = 0; i < adet; i++) {
        uint32_t s;
        size_t ku, mu;
        if (!baslik(a, n, yer, &s, &ku, &mu)) {
            break;
        }
        size_t k = H_KAYIT + ku + mu;
        // sira 2^32'de tassa da dogru karsilastir
        if (sonra == 0 || (int32_t)(s - sonra) > 0) {
            oku_halka(a, n, yer, t, k);
            geri(ctx, s, t + H_KAYIT, ku, t + H_KAYIT + ku, mu);
        }
        yer = (yer + k) % kap;
    }
    return SIRA(a);
}
