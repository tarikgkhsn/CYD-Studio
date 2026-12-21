// _bellek: kapatilan ozelligin RAM'ini aninda geri vermek icin kucuk yardimcilar
// (CYD ve OLED firmware'i). Ilke (sahibin karari): kapali olan ozellik RAM tutmaz.
//
//   bt_birak()      Bluetooth kontrolcusunun acilista ayirdigi dahili RAM'i
//                   (BSS + veri + ROM bolgesi) ESP-IDF yiginina geri verir.
//                   Geri alinamaz: ayni acilista BLE artik baslatilamaz
//                   (esp_bt_controller_init ESP_ERR_INVALID_STATE doner, cokme
//                   yok). BLE'yi acmak = ayari acip yeniden baslatmak.
//                   Donus: kazanilan bayt (<0: yapilamadi).
//   heap_ekle(n)    Dahili RAM'den n baytlik bir blok alip Python yiginina
//                   ekler (gc_add; yigin birden cok parcali). Donus: eklenen
//                   bayt, 0: o buyuklukte tek parca yok.
//   en_buyuk()      Dahili RAM'deki en buyuk tek parca bos blok.
//   yigin_en_az()   Cagiran is parcaciginin yiginda simdiye dek kalan en az
//                   bos bayt (FreeRTOS high-water mark): yigin boyu olcumu.
#include "py/runtime.h"
#include "py/gc.h"
#include "esp_heap_caps.h"
#include "esp_bt.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static bool bt_birakildi = false;

static mp_obj_t bellek_bt_birak(void) {
    if (bt_birakildi) {
        return mp_obj_new_int(0);
    }
    if (esp_bt_controller_get_status() != ESP_BT_CONTROLLER_STATUS_IDLE) {
        return mp_obj_new_int(-1);           // BLE calisiyor
    }
    size_t once = heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
#if CONFIG_IDF_TARGET_ESP32
    if (esp_bt_controller_mem_release(ESP_BT_MODE_BTDM) != ESP_OK) {
#else
    if (esp_bt_controller_mem_release(ESP_BT_MODE_BLE) != ESP_OK) {     // C3: yalniz BLE
#endif
        return mp_obj_new_int(-2);
    }
    bt_birakildi = true;
    return mp_obj_new_int((mp_int_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL) - (mp_int_t)once);
}
static MP_DEFINE_CONST_FUN_OBJ_0(bellek_bt_birak_obj, bellek_bt_birak);

static mp_obj_t bellek_bt_birakildi(void) {
    return mp_obj_new_bool(bt_birakildi);
}
static MP_DEFINE_CONST_FUN_OBJ_0(bellek_bt_birakildi_obj, bellek_bt_birakildi);

static mp_obj_t bellek_heap_ekle(mp_obj_t n_in) {
    mp_int_t n = mp_obj_get_int(n_in) & ~(mp_int_t)63;
    if (n < 4096) {
        return mp_obj_new_int(0);
    }
    void *p = heap_caps_malloc(n, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (p == NULL) {
        return mp_obj_new_int(0);
    }
    gc_add(p, (char *)p + n);
    return mp_obj_new_int(n);
}
static MP_DEFINE_CONST_FUN_OBJ_1(bellek_heap_ekle_obj, bellek_heap_ekle);

static mp_obj_t bellek_en_buyuk(void) {
    return mp_obj_new_int(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT));
}
static MP_DEFINE_CONST_FUN_OBJ_0(bellek_en_buyuk_obj, bellek_en_buyuk);

static mp_obj_t bellek_yigin_en_az(void) {
    return mp_obj_new_int(uxTaskGetStackHighWaterMark(NULL) * sizeof(StackType_t));
}
static MP_DEFINE_CONST_FUN_OBJ_0(bellek_yigin_en_az_obj, bellek_yigin_en_az);

static const mp_rom_map_elem_t bellek_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__bellek) },
    { MP_ROM_QSTR(MP_QSTR_bt_birak), MP_ROM_PTR(&bellek_bt_birak_obj) },
    { MP_ROM_QSTR(MP_QSTR_bt_birakildi), MP_ROM_PTR(&bellek_bt_birakildi_obj) },
    { MP_ROM_QSTR(MP_QSTR_heap_ekle), MP_ROM_PTR(&bellek_heap_ekle_obj) },
    { MP_ROM_QSTR(MP_QSTR_en_buyuk), MP_ROM_PTR(&bellek_en_buyuk_obj) },
    { MP_ROM_QSTR(MP_QSTR_yigin_en_az), MP_ROM_PTR(&bellek_yigin_en_az_obj) },
};
static MP_DEFINE_CONST_DICT(bellek_globals, bellek_globals_table);

const mp_obj_module_t bellek_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&bellek_globals,
};
MP_REGISTER_MODULE(MP_QSTR__bellek, bellek_user_cmodule);
