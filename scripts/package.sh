#!/usr/bin/env bash
# Build RigidForge's Linux packages with Briefcase (M4 task 2; design doc section 6 item 17).
#
#   scripts/package.sh deb        the .deb (Briefcase "system" package) in dist/
#   scripts/package.sh appimage   the AppImage in dist/ (built in Docker)
#   scripts/package.sh run-deb    build and start the .deb build without packaging it
#   scripts/package.sh all        both packages
#
# Briefcase runs on the system Python (/usr/bin/python3): a system package must use the
# interpreter it will depend on. Set BRIEFCASE to override the Briefcase command.
set -euo pipefail
cd "$(dirname "$0")/.."

BRIEFCASE_VERSION="0.4.7"
BRIEFCASE=${BRIEFCASE:-"uvx --python /usr/bin/python3 --from briefcase==${BRIEFCASE_VERSION} briefcase"}
TEMPLATE_URL="https://github.com/beeware/briefcase-linux-appimage-template.git"
TEMPLATE_COMMIT="7f4202ff08129a086ac76a171826c71b54e9e679"
TEMPLATE_DIR="build/templates/briefcase-linux-appimage-template"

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

deb() {
    $BRIEFCASE build linux system --update --update-requirements --no-input
    $BRIEFCASE package linux system --no-input --adhoc-sign
}

appimage() {
    appimage_template
    $BRIEFCASE build linux appimage --update --update-requirements --no-input
    $BRIEFCASE package linux appimage --no-input --adhoc-sign
}

case "${1:-}" in
    deb) deb ;;
    appimage) appimage ;;
    run-deb) $BRIEFCASE run linux system --update --no-input ;;
    all) deb; appimage ;;
    *) echo "usage: $0 {deb|appimage|run-deb|all}" >&2; exit 2 ;;
esac
