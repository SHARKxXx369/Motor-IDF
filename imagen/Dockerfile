FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates git wget flex bison gperf python3 python3-venv cmake ninja-build \
      ccache libffi-dev libssl-dev libusb-1.0-0 xz-utils unzip file \
 && rm -rf /var/lib/apt/lists/*
RUN git clone --depth 1 -b v6.1.1 --recursive --shallow-submodules \
      https://github.com/espressif/esp-idf.git /root/esp/esp-idf
WORKDIR /root/esp/esp-idf
RUN ./install.sh esp32s3
# Poda: sin historial, documentación ni descargas. version.txt sustituye a git describe.
RUN echo v6.1.1 > version.txt \
 && find . -name .git -prune -exec rm -rf {} + \
 && mkdir /tmp/keep && cp -a examples/get-started/hello_world /tmp/keep/ \
 && rm -rf docs examples /root/.espressif/dist /root/.cache \
 && mkdir -p examples/get-started && mv /tmp/keep/hello_world examples/get-started/
COPY idf_build_server.py /opt/idf-server/
WORKDIR /root
