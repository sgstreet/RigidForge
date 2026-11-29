#!/usr/bin/env bash
# Clean-machine test of the packages in dist/ on an Ubuntu 26.04 VM over SSH (M4 task 4).
#
#   scripts/vm-test.sh user@host
#
# Copies the .deb, the AppImage, the Flatpak (when built) and scripts/package_smoke.py to the
# VM, installs the .deb with apt (with passwordless sudo there; otherwise it tests an unpacked
# copy) and the Flatpak for the user (Flatpak itself from apt, its runtime from Flathub), runs
# the smoke test headless from each on one project built here, and checks that all export it
# byte for byte as this source tree does. The GUI checklist is run by hand in the VM.
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=${1:?usage: $0 user@host}
DEB=$(ls dist/rigidforge_*_amd64.deb | tail -1)
APPIMAGE=$(ls dist/RigidForge-*-x86_64.AppImage | tail -1)
FLATPAK=$(ls dist/RigidForge-*-x86_64.flatpak 2>/dev/null | tail -1 || true)
WORK=build/vm-test
rm -rf "$WORK"; mkdir -p "$WORK"

echo "== source tree: build the test project, then export it"
uv run python scripts/package_smoke.py "$WORK/build" > "$WORK/build.log"
uv run python scripts/package_smoke.py "$WORK/source" "$WORK/build/arm.rforge" > "$WORK/source.log"
grep -E "^(check|notices|RESULT)" "$WORK/source.log"

echo "== copy to $HOST"
ssh "$HOST" 'rm -rf ~/rf-test && mkdir -p ~/rf-test'
scp -q "$DEB" "$APPIMAGE" $FLATPAK scripts/package_smoke.py "$HOST:rf-test/"
scp -qr "$WORK/build/arm.rforge" "$HOST:rf-test/project.rforge"

echo "== install the .deb"
# Unattended when sudo needs no password there; otherwise the installed copy is tested if it is
# already installed (sudo apt install ~/rf-test/<deb> in the VM), else an unpacked copy, with
# its package dependencies checked.
DEB_NAME=$(basename "$DEB")
LIB=/usr/lib/rigidforge
if ssh "$HOST" "sudo -n apt-get install -y ~/rf-test/$DEB_NAME" > "$WORK/install.log" 2>&1; then
    echo "installed with apt"
elif ssh "$HOST" "dpkg-query -W -f='\${Version}' rigidforge 2>/dev/null" | grep -q .; then
    echo "already installed: $(ssh "$HOST" "dpkg-query -W -f='\${Version}' rigidforge")"
else
    echo "not installed (sudo needs a password): testing an unpacked copy"
    echo "  to install: sudo apt install ~/rf-test/$DEB_NAME"
    LIB=\$HOME/rf-test/deb-root/usr/lib/rigidforge
    ssh "$HOST" "cd ~/rf-test && rm -rf deb-root && dpkg-deb -x $DEB_NAME deb-root && \
        for dep in \$(dpkg-deb -f $DEB_NAME Depends | tr ',' '\\n' | sed 's/(.*//; s/|.*//'); do \
            dpkg-query -W -f='\${Status}\\n' \$dep 2>/dev/null | grep -q 'ok installed' || \
            echo \"missing dependency: \$dep\"; done"
fi

echo "== smoke test: .deb"
ssh "$HOST" "cd ~/rf-test && PYTHONPATH=$LIB/app:$LIB/app_packages \
    /usr/bin/python3 -s package_smoke.py deb project.rforge" > "$WORK/deb.log" || true
grep -E "^(rigidforge|check|notices|RESULT)" "$WORK/deb.log"

echo "== smoke test: AppImage"
ssh "$HOST" "cd ~/rf-test && chmod +x $(basename "$APPIMAGE") && rm -rf squashfs-root && \
    ./$(basename "$APPIMAGE") --appimage-extract >/dev/null && R=\$PWD/squashfs-root && \
    APPDIR=\$R PYTHONPATH=\$R/usr/app:\$R/usr/app_packages \$R/usr/python/bin/python3 -s \
    package_smoke.py appimage project.rforge; ./$(basename "$APPIMAGE") --version >/dev/null 2>&1 \
    && echo 'mounted run: ok' || echo 'mounted run: failed (FUSE? try APPIMAGE_EXTRACT_AND_RUN=1)'" \
    > "$WORK/appimage.log" || true
grep -E "^(rigidforge|check|notices|RESULT|mounted run)" "$WORK/appimage.log"
grep -q "^mounted run: ok" "$WORK/appimage.log" || status_appimage=1

if [ -n "$FLATPAK" ]; then
    echo "== smoke test: Flatpak"
    # As a user would: Flatpak from apt, Flathub for the runtime, the bundle for this user.
    ssh "$HOST" "command -v flatpak >/dev/null || sudo -n apt-get install -y flatpak >/dev/null; \
        flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo && \
        flatpak install --user -y --noninteractive --reinstall ~/rf-test/$(basename "$FLATPAK") >/dev/null && \
        flatpak info --user --show-permissions io.github.sgstreet.rigidforge | tr '\n' ' '; echo; \
        flatpak run --user --command=sh io.github.sgstreet.rigidforge -c \
        'cd ~/rf-test && PYTHONPATH=/app/briefcase/app:/app/briefcase/app_packages /app/bin/python3 -s package_smoke.py flatpak project.rforge'" \
        > "$WORK/flatpak.log" 2>&1 || true
    grep -E "^(\[Context\]|rigidforge|check|notices|RESULT)" "$WORK/flatpak.log"
    RUNS="deb appimage flatpak"
fi

echo "== exports compared with the source tree"
status=${status_appimage:-0}
for run in ${RUNS:-deb appimage}; do
    if diff <(grep '^sha256' "$WORK/source.log") <(grep '^sha256' "$WORK/$run.log") > "$WORK/$run.diff"; then
        echo "$run: identical ($(grep -c '^sha256' "$WORK/$run.log") files)"
    else
        echo "$run: differs (see $WORK/$run.diff)"; status=1
    fi
    grep -q "^RESULT ok" "$WORK/$run.log" || status=1
done
exit $status
