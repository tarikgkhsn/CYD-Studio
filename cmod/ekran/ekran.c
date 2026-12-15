// _ekran: ILI9341 cizim islerinin C hali (CYD Studio).
//
// Projenin temeli Python; burada yalniz sicak yol var: dikdortgen doldurma,
// 8x8 yazi (tam sayi buyutme), yuvarlak kutu, 16x16 ikon, piksel, cizgi ve
// flash'taki RGB565 veriyi basma. SPI'yi MicroPython'un machine.SPI nesnesi
// uzerinden surer: veri yolu ve DMA ayni kalir, uzun aktarimlarda GIL
// birakilir (diger is parcaciklari calisir). Kilit Python tarafinda
// (ili9341.py) tutulur; bu modul kilitlemez.
//
// Tampon Python heap'inden ayrilir (dahili DRAM'i, TLS icin, yemez).

#include <string.h>
#include "py/runtime.h"
#include "py/mphal.h"
#include "extmod/modmachine.h"
#include "extmod/font_petme128_8x8.h"

#define TAMPON 2048

typedef struct _ekran_obj_t {
    mp_obj_base_t base;
    mp_obj_t spi;
    const mp_machine_spi_p_t *p;
    mp_hal_pin_obj_t cs;
    mp_hal_pin_obj_t dc;
    int w, h;                  // gecerli genislik/yukseklik (kirpma icin)
    uint8_t *buf;
    int32_t buf_renk;          // tampon bu renkle dolu (-1: degil)
} ekran_obj_t;

static void gonder(ekran_obj_t *e, const uint8_t *d, size_t n) {
    if (n) {
        e->p->transfer(MP_OBJ_TO_PTR(e->spi), n, d, NULL);
    }
}

static void komut(ekran_obj_t *e, uint8_t c, const uint8_t *d, size_t n) {
    mp_hal_pin_write(e->dc, 0);
    gonder(e, &c, 1);
    if (n) {
        mp_hal_pin_write(e->dc, 1);
        gonder(e, d, n);
    }
}

// Pencere ac; CS dusuk, DC yuksek (veri) birakir. Bitince bitir().
static void pencere(ekran_obj_t *e, int x, int y, int w, int h) {
    uint8_t k[4];
    int x2 = x + w - 1, y2 = y + h - 1;
    mp_hal_pin_write(e->cs, 0);
    k[0] = x >> 8; k[1] = x; k[2] = x2 >> 8; k[3] = x2;
    komut(e, 0x2A, k, 4);
    k[0] = y >> 8; k[1] = y; k[2] = y2 >> 8; k[3] = y2;
    komut(e, 0x2B, k, 4);
    komut(e, 0x2C, NULL, 0);
    mp_hal_pin_write(e->dc, 1);
}

static void bitir(ekran_obj_t *e) {
    mp_hal_pin_write(e->cs, 1);
}

static inline void koy(uint8_t *b, int renk) {
    b[0] = renk >> 8;
    b[1] = renk;
}

static void doldur(ekran_obj_t *e, int x, int y, int w, int h, int renk) {
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > e->w) { w = e->w - x; }
    if (y + h > e->h) { h = e->h - y; }
    if (w <= 0 || h <= 0) {
        return;
    }
    if (e->buf_renk != renk) {
        for (int i = 0; i < TAMPON; i += 2) {
            koy(e->buf + i, renk);
        }
        e->buf_renk = renk;
    }
    size_t kalan = (size_t)w * h * 2;
    pencere(e, x, y, w, h);
    while (kalan) {
        size_t n = kalan > TAMPON ? TAMPON : kalan;
        gonder(e, e->buf, n);
        kalan -= n;
    }
    bitir(e);
}

// Satir satir uretilen bir pencereyi tamponla akit: her satir 'satir'
// baytlik; dolunca gonder.
typedef struct { ekran_obj_t *e; size_t i; } akis_t;

static uint8_t *akis_yer(akis_t *a, size_t satir) {
    if (a->i + satir > TAMPON) {
        gonder(a->e, a->e->buf, a->i);
        a->i = 0;
    }
    uint8_t *p = a->e->buf + a->i;
    a->i += satir;
    return p;
}

static void akis_bitir(akis_t *a) {
    gonder(a->e, a->e->buf, a->i);
    a->i = 0;
}

// ---------------------------------------------------------------- nesne

static mp_obj_t ekran_make_new(const mp_obj_type_t *type, size_t n_args,
    size_t n_kw, const mp_obj_t *args) {
    mp_arg_check_num(n_args, n_kw, 3, 3, false);
    ekran_obj_t *e = mp_obj_malloc(ekran_obj_t, type);
    e->spi = args[0];
    e->p = (const mp_machine_spi_p_t *)MP_OBJ_TYPE_GET_SLOT_OR_NULL(
        mp_obj_get_type(args[0]), protocol);
    if (e->p == NULL || e->p->transfer == NULL) {
        mp_raise_TypeError(MP_ERROR_TEXT("SPI bekleniyor"));
    }
    e->cs = mp_hal_get_pin_obj(args[1]);
    e->dc = mp_hal_get_pin_obj(args[2]);
    e->w = 320;
    e->h = 240;
    e->buf = m_new(uint8_t, TAMPON);
    e->buf_renk = -1;
    return MP_OBJ_FROM_PTR(e);
}

// boyut(w, h): donusten sonra kirpma sinirlari
static mp_obj_t ekran_boyut(mp_obj_t self, mp_obj_t w, mp_obj_t h) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(self);
    e->w = mp_obj_get_int(w);
    e->h = mp_obj_get_int(h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_3(ekran_boyut_obj, ekran_boyut);

// fill_rect(x, y, w, h, renk)
static mp_obj_t ekran_fill_rect(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    doldur(e, mp_obj_get_int(a[1]), mp_obj_get_int(a[2]),
        mp_obj_get_int(a[3]), mp_obj_get_int(a[4]), mp_obj_get_int(a[5]));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_fill_rect_obj, 6, 6, ekran_fill_rect);

// pixel(x, y, renk)
static mp_obj_t ekran_pixel(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    int x = mp_obj_get_int(a[1]), y = mp_obj_get_int(a[2]);
    if (x < 0 || y < 0 || x >= e->w || y >= e->h) {
        return mp_const_none;
    }
    uint8_t b[2];
    koy(b, mp_obj_get_int(a[3]));
    pencere(e, x, y, 1, 1);
    gonder(e, b, 2);
    bitir(e);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_pixel_obj, 4, 4, ekran_pixel);

// line(x0, y0, x1, y1, renk): Bresenham; yatay/dikey tek dolgu
static mp_obj_t ekran_line(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    int x0 = mp_obj_get_int(a[1]), y0 = mp_obj_get_int(a[2]);
    int x1 = mp_obj_get_int(a[3]), y1 = mp_obj_get_int(a[4]);
    int renk = mp_obj_get_int(a[5]);
    if (y0 == y1) {
        int x = x0 < x1 ? x0 : x1;
        doldur(e, x, y0, abs(x1 - x0) + 1, 1, renk);
        return mp_const_none;
    }
    if (x0 == x1) {
        int y = y0 < y1 ? y0 : y1;
        doldur(e, x0, y, 1, abs(y1 - y0) + 1, renk);
        return mp_const_none;
    }
    // Bresenham; ayni satirdaki (yatik cizgi) ya da ayni sutundaki (dik
    // cizgi) ardisik pikseller tek dolgu olarak gider: piksel basina pencere
    // acmak 200 piksellik caprazda 42 ms surdu.
    int dx = abs(x1 - x0), dy = -abs(y1 - y0);
    int sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    int err = dx + dy;
    int yatik = dx >= -dy;
    int bx = x0, by = y0, uz = 0;    // birikmis parca: baslangic ve uzunluk
    for (;;) {
        uz++;
        if (x0 == x1 && y0 == y1) {
            break;
        }
        int e2 = 2 * err;
        int nx = x0, ny = y0;
        if (e2 >= dy) { err += dy; nx += sx; }
        if (e2 <= dx) { err += dx; ny += sy; }
        if (yatik ? ny != y0 : nx != x0) {
            if (yatik) {
                doldur(e, sx > 0 ? bx : x0, by, uz, 1, renk);
            } else {
                doldur(e, bx, sy > 0 ? by : y0, 1, uz, renk);
            }
            bx = nx; by = ny; uz = 0;
        }
        x0 = nx; y0 = ny;
    }
    if (yatik) {
        doldur(e, sx > 0 ? bx : x0, by, uz, 1, renk);
    } else {
        doldur(e, bx, sy > 0 ? by : y0, 1, uz, renk);
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_line_obj, 6, 6, ekran_line);

// text(s, x, y, renk, zemin, olcek) -> sonraki x
// Tum satir tek pencere; pikseller satir satir tampona uretilir.
static mp_obj_t ekran_text(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    size_t uz;
    const uint8_t *s = (const uint8_t *)mp_obj_str_get_data(a[1], &uz);
    int x = mp_obj_get_int(a[2]), y = mp_obj_get_int(a[3]);
    int fg = mp_obj_get_int(a[4]), bg = mp_obj_get_int(a[5]);
    int sc = mp_obj_get_int(a[6]);
    if (sc < 1) {
        sc = 1;
    }
    int cw = 8 * sc;
    if (y < 0 || y + cw > e->h) {
        return MP_OBJ_NEW_SMALL_INT(x);
    }
    size_t bas = 0;
    while (bas < uz && x < 0) {
        x += cw;
        bas++;
    }
    int sigar = x < e->w ? (e->w - x) / cw : 0;
    size_t adet = uz - bas;
    if ((int)adet > sigar) {
        adet = sigar > 0 ? sigar : 0;
    }
    if (adet == 0) {
        return MP_OBJ_NEW_SMALL_INT(x);
    }
    s += bas;
    e->buf_renk = -1;
    uint8_t f[2], z[2];
    koy(f, fg);
    koy(z, bg);
    size_t satir = adet * cw * 2;
    akis_t ak = { e, 0 };
    pencere(e, x, y, adet * cw, cw);
    for (int py = 0; py < cw; py++) {
        int r = py / sc;
        uint8_t *p = akis_yer(&ak, satir);
        for (size_t c = 0; c < adet; c++) {
            int ch = s[c];
            if (ch < 32 || ch > 127) {
                ch = 127;
            }
            const uint8_t *g = &font_petme128_8x8[(ch - 32) * 8];
            for (int col = 0; col < 8; col++) {
                const uint8_t *src = (g[col] >> r) & 1 ? f : z;
                for (int k = 0; k < sc; k++) {
                    *p++ = src[0];
                    *p++ = src[1];
                }
            }
        }
    }
    akis_bitir(&ak);
    bitir(e);
    return MP_OBJ_NEW_SMALL_INT(x + adet * cw);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_text_obj, 7, 7, ekran_text);

// yuvarlak(x, y, w, h, renk, zemin, kose): kose[i] = i. satirin iceri
// girintisi; kose disi zemin renginde. Tek pencere.
static mp_obj_t ekran_yuvarlak(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    int x = mp_obj_get_int(a[1]), y = mp_obj_get_int(a[2]);
    int w = mp_obj_get_int(a[3]), h = mp_obj_get_int(a[4]);
    int renk = mp_obj_get_int(a[5]), zemin = mp_obj_get_int(a[6]);
    mp_buffer_info_t kb;
    mp_get_buffer_raise(a[7], &kb, MP_BUFFER_READ);
    const uint8_t *kose = kb.buf;
    int r = kb.len;
    if (w <= 0 || h <= 0) {
        return mp_const_none;
    }
    if (x < 0 || y < 0 || x + w > e->w || y + h > e->h || h < 2 * r
        || (size_t)w * 2 > TAMPON) {
        // ekran disina tasan kutu: koseler yerine kirpilmis dolgu
        doldur(e, x, y + r, w, h - 2 * r, renk);
        for (int i = 0; i < r; i++) {
            doldur(e, x + kose[i], y + i, w - 2 * kose[i], 1, renk);
            doldur(e, x + kose[i], y + h - 1 - i, w - 2 * kose[i], 1, renk);
        }
        return mp_const_none;
    }
    e->buf_renk = -1;
    size_t satir = (size_t)w * 2;
    akis_t ak = { e, 0 };
    pencere(e, x, y, w, h);
    for (int i = 0; i < h; i++) {
        int k = i < r ? kose[i] : (i >= h - r ? kose[h - 1 - i] : 0);
        uint8_t *p = akis_yer(&ak, satir);
        for (int j = 0; j < w; j++, p += 2) {
            koy(p, (j < k || j >= w - k) ? zemin : renk);
        }
    }
    akis_bitir(&ak);
    bitir(e);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_yuvarlak_obj, 8, 8, ekran_yuvarlak);

// ikon(veri, x, y, renk, zemin, olcek): 16x16, satir basina 2 bayt, MSB sol
static mp_obj_t ekran_ikon(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    mp_buffer_info_t vb;
    mp_get_buffer_raise(a[1], &vb, MP_BUFFER_READ);
    if (vb.len < 32) {
        mp_raise_ValueError(MP_ERROR_TEXT("ikon 32 bayt"));
    }
    const uint8_t *v = vb.buf;
    int x = mp_obj_get_int(a[2]), y = mp_obj_get_int(a[3]);
    int fg = mp_obj_get_int(a[4]), bg = mp_obj_get_int(a[5]);
    int sc = mp_obj_get_int(a[6]);
    int nn = 16 * sc;
    if (sc < 1 || x < 0 || y < 0 || x + nn > e->w || y + nn > e->h
        || (size_t)nn * 2 > TAMPON) {
        return mp_const_none;
    }
    e->buf_renk = -1;
    uint8_t f[2], z[2];
    koy(f, fg);
    koy(z, bg);
    akis_t ak = { e, 0 };
    pencere(e, x, y, nn, nn);
    for (int py = 0; py < nn; py++) {
        int r = py / sc;
        int bits = (v[2 * r] << 8) | v[2 * r + 1];
        uint8_t *p = akis_yer(&ak, (size_t)nn * 2);
        for (int col = 0; col < 16; col++) {
            const uint8_t *src = bits & (0x8000 >> col) ? f : z;
            for (int k = 0; k < sc; k++) {
                *p++ = src[0];
                *p++ = src[1];
            }
        }
    }
    akis_bitir(&ak);
    bitir(e);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_ikon_obj, 7, 7, ekran_ikon);

// blit(veri, x, y, w, h): RGB565 (buyuk endian). Veri flash'ta olabilir
// (gomulu logo): DMA flash'tan okuyamaz, tampondan gecirilir.
static mp_obj_t ekran_blit(size_t n, const mp_obj_t *a) {
    ekran_obj_t *e = MP_OBJ_TO_PTR(a[0]);
    mp_buffer_info_t vb;
    mp_get_buffer_raise(a[1], &vb, MP_BUFFER_READ);
    int x = mp_obj_get_int(a[2]), y = mp_obj_get_int(a[3]);
    int w = mp_obj_get_int(a[4]), h = mp_obj_get_int(a[5]);
    size_t top = (size_t)w * h * 2;
    if (w <= 0 || h <= 0 || x < 0 || y < 0 || x + w > e->w || y + h > e->h
        || vb.len < top) {
        return mp_const_none;
    }
    e->buf_renk = -1;
    const uint8_t *src = vb.buf;
    pencere(e, x, y, w, h);
    while (top) {
        size_t k = top > TAMPON ? TAMPON : top;
        memcpy(e->buf, src, k);
        gonder(e, e->buf, k);
        src += k;
        top -= k;
    }
    bitir(e);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(ekran_blit_obj, 6, 6, ekran_blit);

static const mp_rom_map_elem_t ekran_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_boyut), MP_ROM_PTR(&ekran_boyut_obj) },
    { MP_ROM_QSTR(MP_QSTR_fill_rect), MP_ROM_PTR(&ekran_fill_rect_obj) },
    { MP_ROM_QSTR(MP_QSTR_pixel), MP_ROM_PTR(&ekran_pixel_obj) },
    { MP_ROM_QSTR(MP_QSTR_line), MP_ROM_PTR(&ekran_line_obj) },
    { MP_ROM_QSTR(MP_QSTR_text), MP_ROM_PTR(&ekran_text_obj) },
    { MP_ROM_QSTR(MP_QSTR_yuvarlak), MP_ROM_PTR(&ekran_yuvarlak_obj) },
    { MP_ROM_QSTR(MP_QSTR_ikon), MP_ROM_PTR(&ekran_ikon_obj) },
    { MP_ROM_QSTR(MP_QSTR_blit), MP_ROM_PTR(&ekran_blit_obj) },
};
static MP_DEFINE_CONST_DICT(ekran_locals, ekran_locals_table);

static MP_DEFINE_CONST_OBJ_TYPE(
    ekran_type,
    MP_QSTR_Ekran,
    MP_TYPE_FLAG_NONE,
    make_new, ekran_make_new,
    locals_dict, &ekran_locals
    );

static const mp_rom_map_elem_t ekran_module_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__ekran) },
    { MP_ROM_QSTR(MP_QSTR_Ekran), MP_ROM_PTR(&ekran_type) },
};
static MP_DEFINE_CONST_DICT(ekran_module_globals, ekran_module_table);

const mp_obj_module_t ekran_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&ekran_module_globals,
};

MP_REGISTER_MODULE(MP_QSTR__ekran, ekran_user_cmodule);
