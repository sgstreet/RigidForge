#!/usr/bin/env bash
# Build RigidForge's Linux packages with Briefcase (M4 task 2; design doc section 6 item 17).
#
#   scripts/package.sh deb        the .deb (Briefcase "system" package) in dist/
#   scripts/package.sh appimage   the AppImage in dist/ (built in Docker)
#   scripts/package.sh flatpak    a single-file Flatpak bundle in dist/
#   scripts/package.sh run-deb    build and start the .deb build without packaging it
#   scripts/package.sh all        all three packages
#
# Briefcase runs on the system Python (/usr/bin/python3): a system package must use the
# interpreter it will depend on. Set BRIEFCASE to override the Briefcase command, and
# DEB_TARGET (for example ubuntu:resolute) to build the .deb in a Docker image of that
# distribution instead of for this machine (the release workflow does both).
set -euo pipefail
cd "$(dirname "$0")/.."

BRIEFCASE_VERSION="0.4.7"
BRIEFCASE=${BRIEFCASE:-"uvx --python /usr/bin/python3 --from briefcase==${BRIEFCASE_VERSION} briefcase"}
TEMPLATE_URL="https://github.com/beeware/briefcase-linux-appimage-template.git"
TEMPLATE_COMMIT="7f4202ff08129a086ac76a171826c71b54e9e679"
TEMPLATE_DIR="build/templates/briefcase-linux-appimage-template"

VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -1)

fresh() {
    # Briefcase's --update refreshes the app code but not a build folder made for another
    # version (paths such as rigidforge-0.1.0/ stay, and the .deb build then fails to find
    # its launcher): start the format's build folder afresh when the version changes.
    local dir="build/rigidforge/$1"
    if [ -d "$dir" ] && [ "$(cat "$dir/.rigidforge-version" 2>/dev/null)" != "$VERSION" ]; then
        echo "== $1: build folder is for another version; starting afresh"
        rm -rf "$dir"
    fi
}

stamp() {
    echo "$VERSION" > "build/rigidforge/$1/.rigidforge-version"
}

appimage_template() {
    # Briefcase 0.4.6/0.4.7 and their AppImage template disagree (host_arch): use the
    # template at the commit before the change, as a local clone.
    if [ ! -d "$TEMPLATE_DIR/.git" ]; then
        mkdir -p "$(dirname "$TEMPLATE_DIR")"
        git clone --quiet "$TEMPLATE_URL" "$TEMPLATE_DIR"
    fi
    git -C "$TEMPLATE_DIR" checkout --quiet --force "$TEMPLATE_COMMIT"
    # The template's launcher starts Python as a child of bash, so a SIGTERM to the AppImage
    # never reaches the app (M4 task 3): exec Python instead.
    sed -i 's|^"${APPDIR}/usr/python/bin/python3"|exec &|' \
        "$TEMPLATE_DIR/{{ cookiecutter.format }}/{{ cookiecutter.formal_name }}.AppDir/usr/bin/"*
}

flatpak_builder() {
    # Briefcase runs `flatpak-builder`. Use the distribution's when it is installed (the
    # release workflow installs it: on GitHub's runner the sandboxed Flathub build could not
    # see the SDK Briefcase had installed), else the Flathub build of it (org.flatpak.Builder,
    # installed for the user, as on the development machine). Either way, through a wrapper
    # that turns rofiles-fuse off: the Flathub build cannot start it inside its sandbox, and a
    # CI runner may have no FUSE; it only saves disk space while building.
    local real
    if real=$(command -v flatpak-builder); then
        real=$(printf '%q' "$real")
    else
        real="flatpak run --user org.flatpak.Builder"
    fi
    local tools="$PWD/build/tools"
    mkdir -p "$tools"
    cat > "$tools/flatpak-builder" <<WRAP
#!/bin/sh
case "\$1" in
    --version) exec $real "\$@" ;;
    *) exec $real --disable-rofiles-fuse "\$@" ;;
esac
WRAP
    chmod +x "$tools/flatpak-builder"
    export PATH="$tools:$PATH"
}

flatpak_bundle() {
    flatpak_builder
    fresh linux/flatpak
    $BRIEFCASE build linux flatpak --update --update-requirements --no-input
    stamp linux/flatpak
    $BRIEFCASE package linux flatpak --no-input --adhoc-sign
}

deb() {
    local target=()
    if [ -n "${DEB_TARGET:-}" ]; then
        target=(--target "$DEB_TARGET")
    fi
    fresh ubuntu
    $BRIEFCASE build linux system "${target[@]}" --update --update-requirements --no-input
    stamp ubuntu
    $BRIEFCASE package linux system "${target[@]}" --no-input --adhoc-sign
}

appimage() {
    appimage_template
    fresh linux/appimage
    $BRIEFCASE build linux appimage --update --update-requirements --no-input
    stamp linux/appimage
    $BRIEFCASE package linux appimage --no-input --adhoc-sign
}

case "${1:-}" in
    deb) deb ;;
    appimage) appimage ;;
    flatpak) flatpak_bundle ;;
    run-deb) $BRIEFCASE run linux system --update --no-input ;;
    all) deb; appimage; flatpak_bundle ;;
    *) echo "usage: $0 {deb|appimage|flatpak|run-deb|all}" >&2; exit 2 ;;
esac
