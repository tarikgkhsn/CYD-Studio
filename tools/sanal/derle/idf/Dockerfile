# CYD Studio sanal laboratuvar: ESP-IDF C derleyici. Sablon projeler ESP32 ve ESP32-C3 icin onceden
# derlenmis; kullanicinin main.c dosyasi artimli derlenir (tam IDF derlemesi dakikalar surer).
FROM espressif/idf:v5.5.1
# sablonlar /w altinda derlenir (CMake mutlak yolu kaydeder); kosarken /w tmpfs, sablon oraya kopyalanir
COPY sablon /w/esp32
COPY sablon /w/esp32c3
COPY derle.sh /usr/local/bin/derle.sh
SHELL ["/bin/bash", "-c"]
RUN chmod +x /usr/local/bin/derle.sh && . /opt/esp/idf/export.sh && \
    cd /w/esp32 && idf.py set-target esp32 && idf.py build && \
    cd /w/esp32c3 && idf.py set-target esp32c3 && idf.py build && \
    mkdir -p /opt/sablon && mv /w/esp32 /w/esp32c3 /opt/sablon/ && chmod -R a+rwX /opt/sablon
ENTRYPOINT []
