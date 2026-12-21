# ESP32-C3 firmware'i: ekran C modulu yok; _bellek ve _halka (mantik C'de: Rust kutuphanesi Xtensa icin)
include(${CMAKE_CURRENT_LIST_DIR}/bellek/micropython.cmake)
add_library(usermod_halka INTERFACE)
target_sources(usermod_halka INTERFACE ${CMAKE_CURRENT_LIST_DIR}/halka/halka.c ${CMAKE_CURRENT_LIST_DIR}/halka/halka_c.c)
target_include_directories(usermod_halka INTERFACE ${CMAKE_CURRENT_LIST_DIR}/halka)
# C3'un RTC bellegi 8 KB (hizli bellek, ayni zamanda uyku kodu): log alani kucuk
target_compile_definitions(usermod_halka INTERFACE HALKA_RTC_BOYUT=2048)
target_link_libraries(usermod INTERFACE usermod_halka)
