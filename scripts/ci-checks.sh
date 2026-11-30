#!/usr/bin/env bash
# The CI checks in a fresh Ubuntu 26.04 container (.github/workflows/ci.yml; M4 task 6).
#
#   scripts/ci-checks.sh            run as root in the container, from the repository
#
# Installs the libraries Qt and VTK need without a desktop, then, as an ordinary user (some
# tests check permission errors, which root never gets), installs uv and runs ruff, pyright
# and pytest. The GUI tests run on Qt's X11 platform under Xvfb with Mesa's software OpenGL:
# on GitHub's Ubuntu 24.04 runner, the offscreen platform made VTK crash while rendering.
# The same script dry-runs CI locally:
#
#   docker run --rm -v "$PWD":/src:ro ubuntu:26.04 bash -c \
#       'cp -r /src /work && cd /work && bash scripts/ci-checks.sh'
set -euo pipefail
UV_VERSION=0.13.8

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    ca-certificates curl git xvfb xauth \
    libegl1 libgl1 libglx-mesa0 libopengl0 libegl-mesa0 libgl1-mesa-dri \
    libxkbcommon0 libxkbcommon-x11-0 libfontconfig1 fonts-dejavu-core libdbus-1-3 \
    libglib2.0-0t64 libatomic1 libx11-6 libxrender1 libxcursor1 libxt6t64 \
    libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
    libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libxcb-xfixes0 \
    > /dev/null

id tester > /dev/null 2>&1 || useradd -m tester
chown -R tester "$PWD"
runuser -u tester -- env UV_VERSION="$UV_VERSION" bash -euo pipefail -c '
    curl -LsSf "https://astral.sh/uv/$UV_VERSION/install.sh" | sh > /dev/null
    export PATH="$HOME/.local/bin:$PATH" QT_API=pyside6 QT_QPA_PLATFORM=xcb
    uv sync --locked -q
    echo "== ruff"; uv run ruff check; uv run ruff format --check
    echo "== pyright"; uv run pyright
    echo "== pytest"
    xvfb-run -a -s "-screen 0 1920x1080x24" uv run pytest -q
'
