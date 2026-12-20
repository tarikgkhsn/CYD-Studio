// _halka: canli log icin halka tampon. Mantik Rust'ta (rust/halka, no_std):
// butun indeks/sinir hesaplari guvenli Rust; bu dosya yalniz MicroPython koprusu.
//
//   h = _halka.rtc()             RTC bellegindeki kalici alan (Python RAM'i harcamaz)
//   _halka.rtc_korundu()         onceki acilisin satirlari korundu mu
//   h = _halka.Halka(n)          n baytlik arena (Python yiginda TEK parca, bir kez)
//   h.ekle(kaynak, satir) -> sira
//   h.oku(sonra, kaynak=None) -> ([(sira, kaynak, satir), ...], son_sira)
//   h.temizle()                  satirlar gider, sira korunur
//   h.sira_ata(n) -> bool        bos arenada sira sayaci (boyut degisince tasima)
//   h.son() -> son sira    h.adet() -> satir sayisi    h.boyut() -> arena bayt
//
// Eskiden: Python listesinde (sira, kaynak, satir) demetleri, satir basina ~90 bayt
// ve her eski satir silinince yiginda cop. Simdi satir basina 7 bayt baslik + metin.
#include "py/runtime.h"
#include "py/obj.h"
#include "py/objstr.h"

// ESP8266: kullanici C modulleri varsayilan olarak IRAM'e (32 KB, dolu) gider;
// bu kod sicak yol degil, flash'tan (irom) calisir.
// (ESP8266 = Xtensa LX106, call0 ABI; ESP32 windowed ABI kullanir.)
#if defined(__XTENSA__) && defined(__XTENSA_CALL0_ABI__)
#define H_FLASH __attribute__((section(".irom0.text")))
#else
#define H_FLASH
#endif

#if !(defined(__XTENSA__) && defined(__XTENSA_CALL0_ABI__))
#include "esp_attr.h"
#define HALKA_RTC 1
#endif

// RTC yavas belleginde (ESP32'de iki cekirdekten de erisilir) kalici log alani:
// Python yigininin disinda, resetten sonra da korunur (cokme sonrasi son satirlar
// gorulur); guc kesilince rastgele olur, acilista Rust dogrular, tutarsizsa sifirlar.
// Boyut firmware ayarlariyla birlikte secildi: RTC.memory() 64 bayt, ULP payi 512.
// ESP8266'da (NodeMCU) RTC kullanici bellegi 512 bayt: rtc() None doner, log
// Python yigininda Halka(n) ile tutulur. Mantik orada halka_c.c (ayni ABI).
#ifdef HALKA_RTC
#ifndef HALKA_RTC_BOYUT
#define HALKA_RTC_BOYUT (7168)
#endif
static RTC_NOINIT_ATTR uint32_t halka_rtc_alan[HALKA_RTC_BOYUT / 4];
#endif

// Rust (libcyd_halka.a) ya da ESP8266'da halka_c.c
typedef void (*halka_geri_t)(void *ctx, uint32_t sira, const uint8_t *k, size_t kn, const uint8_t *m, size_t mn);
extern int32_t halka_ac(uint8_t *a, size_t n);
extern uint32_t halka_ekle(uint8_t *a, size_t n, const uint8_t *k, size_t kn, const uint8_t *m, size_t mn);
extern void halka_temizle(uint8_t *a, size_t n);
extern uint32_t halka_durum(uint8_t *a, size_t n, uint32_t *adet);
extern int32_t halka_sira_ata(uint8_t *a, size_t n, uint32_t sira);
extern uint32_t halka_gez(uint8_t *a, size_t n, uint32_t sonra, halka_geri_t geri, void *ctx);

typedef struct {
    mp_obj_base_t base;
    uint8_t *a;
    size_t n;
} halka_obj_t;

H_FLASH static mp_obj_t halka_make_new(const mp_obj_type_t *type, size_t n_args, size_t n_kw, const mp_obj_t *args) {
    mp_arg_check_num(n_args, n_kw, 1, 1, false);
    mp_int_t n = mp_obj_get_int(args[0]);
    if (n < 512 || n > 65536) {
        mp_raise_ValueError(MP_ERROR_TEXT("boyut 512..65536"));
    }
    halka_obj_t *h = mp_obj_malloc(halka_obj_t, type);
    h->a = m_new(uint8_t, n);
    h->n = n;
    memset(h->a, 0, n);
    if (halka_ac(h->a, h->n) != 0) {
        mp_raise_ValueError(MP_ERROR_TEXT("arena kucuk"));
    }
    return MP_OBJ_FROM_PTR(h);
}

H_FLASH static mp_obj_t halka_ekle_m(mp_obj_t self_in, mp_obj_t k_in, mp_obj_t m_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    size_t kn, mn;
    const char *k = mp_obj_str_get_data(k_in, &kn);
    const char *m = mp_obj_str_get_data(m_in, &mn);
    return mp_obj_new_int_from_uint(halka_ekle(h->a, h->n, (const uint8_t *)k, kn, (const uint8_t *)m, mn));
}
static MP_DEFINE_CONST_FUN_OBJ_3(halka_ekle_obj, halka_ekle_m);

typedef struct {
    mp_obj_t liste;
    const char *suz;      // kaynak suzgeci (NULL: hepsi)
    size_t suz_n;
} gez_ctx_t;

H_FLASH static void gez_geri(void *ctx_, uint32_t sira, const uint8_t *k, size_t kn, const uint8_t *m, size_t mn) {
    gez_ctx_t *ctx = ctx_;
    if (ctx->suz && (kn != ctx->suz_n || memcmp(k, ctx->suz, kn) != 0)) {
        return;
    }
    mp_obj_t t[3] = {
        mp_obj_new_int_from_uint(sira),
        mp_obj_new_str((const char *)k, kn),
        mp_obj_new_str((const char *)m, mn),
    };
    mp_obj_list_append(ctx->liste, mp_obj_new_tuple(3, t));
}

H_FLASH static mp_obj_t halka_oku_m(size_t n_args, const mp_obj_t *args) {
    halka_obj_t *h = MP_OBJ_TO_PTR(args[0]);
    uint32_t sonra = n_args > 1 ? (uint32_t)mp_obj_get_int_truncated(args[1]) : 0;
    gez_ctx_t ctx = { mp_obj_new_list(0, NULL), NULL, 0 };
    if (n_args > 2 && args[2] != mp_const_none) {
        ctx.suz = mp_obj_str_get_data(args[2], &ctx.suz_n);
    }
    uint32_t son = halka_gez(h->a, h->n, sonra, gez_geri, &ctx);
    mp_obj_t r[2] = { ctx.liste, mp_obj_new_int_from_uint(son) };
    return mp_obj_new_tuple(2, r);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(halka_oku_obj, 1, 3, halka_oku_m);

H_FLASH static mp_obj_t halka_temizle_m(mp_obj_t self_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    halka_temizle(h->a, h->n);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(halka_temizle_obj, halka_temizle_m);

H_FLASH static mp_obj_t halka_son_m(mp_obj_t self_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    return mp_obj_new_int_from_uint(halka_durum(h->a, h->n, NULL));
}
static MP_DEFINE_CONST_FUN_OBJ_1(halka_son_obj, halka_son_m);

H_FLASH static mp_obj_t halka_adet_m(mp_obj_t self_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    uint32_t adet = 0;
    halka_durum(h->a, h->n, &adet);
    return mp_obj_new_int_from_uint(adet);
}
static MP_DEFINE_CONST_FUN_OBJ_1(halka_adet_obj, halka_adet_m);

H_FLASH static mp_obj_t halka_boyut_m(mp_obj_t self_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    return mp_obj_new_int_from_uint(h->n);
}
static MP_DEFINE_CONST_FUN_OBJ_1(halka_boyut_obj, halka_boyut_m);

H_FLASH static mp_obj_t halka_sira_ata_m(mp_obj_t self_in, mp_obj_t s_in) {
    halka_obj_t *h = MP_OBJ_TO_PTR(self_in);
    return mp_obj_new_bool(halka_sira_ata(h->a, h->n, (uint32_t)mp_obj_get_int_truncated(s_in)) == 0);
}
static MP_DEFINE_CONST_FUN_OBJ_2(halka_sira_ata_obj, halka_sira_ata_m);

static const mp_rom_map_elem_t halka_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_sira_ata), MP_ROM_PTR(&halka_sira_ata_obj) },
    { MP_ROM_QSTR(MP_QSTR_ekle), MP_ROM_PTR(&halka_ekle_obj) },
    { MP_ROM_QSTR(MP_QSTR_oku), MP_ROM_PTR(&halka_oku_obj) },
    { MP_ROM_QSTR(MP_QSTR_temizle), MP_ROM_PTR(&halka_temizle_obj) },
    { MP_ROM_QSTR(MP_QSTR_son), MP_ROM_PTR(&halka_son_obj) },
    { MP_ROM_QSTR(MP_QSTR_adet), MP_ROM_PTR(&halka_adet_obj) },
    { MP_ROM_QSTR(MP_QSTR_boyut), MP_ROM_PTR(&halka_boyut_obj) },
};
static MP_DEFINE_CONST_DICT(halka_locals, halka_locals_table);

static MP_DEFINE_CONST_OBJ_TYPE(halka_type, MP_QSTR_Halka, MP_TYPE_FLAG_NONE,
    make_new, halka_make_new, locals_dict, &halka_locals);

#ifdef HALKA_RTC
// Tekil RTC nesnesi: GC disinda (statik), alan RTC'de. Ilk cagrida dogrulanir.
static halka_obj_t halka_rtc_nesne = { { &halka_type }, (uint8_t *)halka_rtc_alan, HALKA_RTC_BOYUT };
static int halka_rtc_acildi = -2;      // -2: henuz acilmadi, 0: satirlar korundu, 1: sifirlandi

H_FLASH static mp_obj_t halka_rtc_m(void) {
    if (halka_rtc_acildi == -2) {
        halka_rtc_acildi = halka_ac(halka_rtc_nesne.a, halka_rtc_nesne.n);
    }
    if (halka_rtc_acildi < 0) {
        return mp_const_none;
    }
    return MP_OBJ_FROM_PTR(&halka_rtc_nesne);
}

H_FLASH static mp_obj_t halka_rtc_korundu_m(void) {
    return mp_obj_new_bool(halka_rtc_acildi == 0);
}
#else
H_FLASH static mp_obj_t halka_rtc_m(void) {
    return mp_const_none;
}
H_FLASH static mp_obj_t halka_rtc_korundu_m(void) {
    return mp_const_false;
}
#endif
static MP_DEFINE_CONST_FUN_OBJ_0(halka_rtc_obj, halka_rtc_m);
static MP_DEFINE_CONST_FUN_OBJ_0(halka_rtc_korundu_obj, halka_rtc_korundu_m);

static const mp_rom_map_elem_t halka_module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__halka) },
    { MP_ROM_QSTR(MP_QSTR_Halka), MP_ROM_PTR(&halka_type) },
    { MP_ROM_QSTR(MP_QSTR_rtc), MP_ROM_PTR(&halka_rtc_obj) },
    { MP_ROM_QSTR(MP_QSTR_rtc_korundu), MP_ROM_PTR(&halka_rtc_korundu_obj) },
};
static MP_DEFINE_CONST_DICT(halka_module_globals, halka_module_globals_table);

const mp_obj_module_t halka_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&halka_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR__halka, halka_user_cmodule);
