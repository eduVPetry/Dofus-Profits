# The package for Linux, built on Debian 12 so that it runs wherever glibc is 2.36 or newer (see
# packaging/proof/linux/Dockerfile, which this follows).
#
# Built by build.sh (next to this file), with a copy of the files it needs as the context.
FROM debian:12-slim

# Tesseract and its models are copied into the package. The X, OpenGL and font libraries are the
# ones Qt's plugins link to: PyInstaller collects whatever is installed here. gcc compiles evdev.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates binutils gcc libc6-dev \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-por tesseract-ocr-fra tesseract-ocr-spa tesseract-ocr-deu \
        libgl1 libegl1 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 \
        libxkbcommon0 libxkbcommon-x11-0 libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
        libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
    && rm -rf /var/lib/apt/lists/*

# Debian 12 has no Python 3.15: uv installs its own build, which itself needs only an old glibc
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy

WORKDIR /work
COPY requirements.txt constraints.txt overrides.txt ./
COPY packaging/requirements.txt packaging/
RUN uv venv --python 3.15 /opt/venv \
    && uv pip install --python /opt/venv -r requirements.txt -r packaging/requirements.txt \
        -c constraints.txt --override overrides.txt

COPY . .
# The image only builds if everything bundled has its licence, and the libraries under the GPL or LGPL
# their source code, which the build downloads from Debian (deb-src)
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && /opt/venv/bin/python packaging/build.py --out /work/out
