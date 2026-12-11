# Linux build of the packaging proof on an older system.
#
# A PyInstaller build runs only where glibc is at least as new as on the build system. Built on
# Fedora 45 it needs 2.44; built here, Debian 12's 2.36. Qt sets the floor anyway: PySide6 6.12's
# Linux wheels need glibc 2.34. Debian 12 also ships Tesseract 5 (5.3), the major version the
# OCR settings were tuned with; Ubuntu 22.04 (glibc 2.35) ships Tesseract 4.
#
# Built by build.sh (next to this file), with a copy of the files it needs as the context.
FROM debian:12-slim

# Tesseract and its models are copied into the build. The X, OpenGL and font libraries are the
# ones Qt's plugins link to: PyInstaller collects whatever is installed here.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates binutils \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-por \
        libgl1 libegl1 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0 \
        libxkbcommon0 libxkbcommon-x11-0 libx11-xcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 \
        libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
    && rm -rf /var/lib/apt/lists/*

# Debian 12 has no Python 3.15: uv installs its own build, which itself needs only an old glibc
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy

WORKDIR /work
COPY packaging/proof/requirements.txt packaging/proof/
RUN uv venv --python 3.15 /opt/venv && uv pip install --python /opt/venv -r packaging/proof/requirements.txt

COPY . .
# Build, then run the checks without a window: the image only builds if they pass, and if everything
# bundled has its licence
RUN /opt/venv/bin/python packaging/proof/build.py --out /work/out \
    && QT_QPA_PLATFORM=offscreen /work/out/dist/DofusProfitsProof/DofusProfitsProof --self-test
