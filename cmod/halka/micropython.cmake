# _halka: canli log halka tamponu. Mantik Rust'ta (rust/halka); libcyd_halka.a
# nvk-build2'de rust/halka/derle.sh ile uretilir ve buraya kopyalanir.
add_library(usermod_halka INTERFACE)
target_sources(usermod_halka INTERFACE ${CMAKE_CURRENT_LIST_DIR}/halka.c)
target_include_directories(usermod_halka INTERFACE ${CMAKE_CURRENT_LIST_DIR})
target_link_libraries(usermod_halka INTERFACE ${CMAKE_CURRENT_LIST_DIR}/libcyd_halka.a)
target_link_libraries(usermod INTERFACE usermod_halka)
