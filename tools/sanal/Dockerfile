# CYD Studio sanal kart denemesi: Espressif QEMU (ESP32, Xtensa)
FROM espressif/idf:v5.5.1
RUN python3 $IDF_PATH/tools/idf_tools.py install qemu-xtensa &&     ln -s $(find /opt/esp/tools/qemu-xtensa -name qemu-system-xtensa -type f | head -1) /usr/local/bin/qemu-system-xtensa
