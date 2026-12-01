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
APP_ID="io.github.sgstreet.rigidforge"
MIME_TYPE="application/x-rigidforge"
MIME_XML="packaging/$APP_ID.xml"
ICON_SIZES="16 24 32 48 64 128 256 512"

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

document_type() {
    # The .rforge file type (issue #9; design doc section 7): Briefcase 0.4.7's Linux
    # templates ignore [tool.briefcase.app.*.document_type], so add it here. $1 is the
    # share/ folder to install into, $2 the desktop entry to give the MIME type. The
    # document icon is the app icon until the brand kit has one; its name starts with the
    # app ID, the only names a Flatpak may export.
    local share="$1" entry="$2" size
    install -D -m 0644 "$MIME_XML" "$share/mime/packages/$APP_ID.xml"
    for size in $ICON_SIZES; do
        install -D -m 0644 "src/rigidforge/ui/brand/rigidforge-icon-$size.png" \
            "$share/icons/hicolor/${size}x${size}/mimetypes/$APP_ID-project.png"
    done
    if ! grep -q '^MimeType=' "$entry"; then
        echo "MimeType=$MIME_TYPE;" >> "$entry"
    fi
}

flatpak_document_type() {
    # The Flatpak's "resources" module installs the desktop entry and copies icons/ to
    # /app/share/icons: put the MIME icons there, and have the module install the MIME file.
    local dir="build/rigidforge/linux/flatpak"
    document_type "$dir/share" "$dir/$APP_ID.desktop"
    mkdir -p "$dir/icons"
    cp -r "$dir/share/icons/hicolor" "$dir/icons/"
    cp "$dir/share/mime/packages/$APP_ID.xml" "$dir/$APP_ID.xml"
    if ! grep -q "/app/share/mime/packages" "$dir/manifest.yml"; then
        sed -i "s|^      - cp --archive icons /app/share/icons\$|&\n      - install -D $APP_ID.xml /app/share/mime/packages/$APP_ID.xml|" \
            "$dir/manifest.yml"
        sed -i "s|^        path: $APP_ID.desktop\$|&\n      - type: file\n        path: $APP_ID.xml|" \
            "$dir/manifest.yml"
        grep -q "/app/share/mime/packages" "$dir/manifest.yml" \
            || { echo "package.sh: could not add the MIME type to the Flatpak manifest" >&2; exit 1; }
    fi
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

flatpak_manifest_current() {
    # Briefcase writes the finish args into manifest.yml only at create: a build folder whose
    # manifest lacks one of pyproject.toml's granted args is stale.
    python3 - "$1" <<'PY'
import sys, tomllib
args = tomllib.load(open("pyproject.toml", "rb"))["tool"]["briefcase"]["app"]["rigidforge"]["linux"]["flatpak"]["finish_arg"]
manifest = open(sys.argv[1]).read()
sys.exit(0 if all(f"--{a}\n" in manifest for a, on in args.items() if on) else 1)
PY
}

flatpak_bundle() {
    flatpak_builder
    fresh linux/flatpak
    local manifest=build/rigidforge/linux/flatpak/manifest.yml
    if [ -f "$manifest" ] && ! flatpak_manifest_current "$manifest"; then
        echo "== linux/flatpak: the manifest's permissions are out of date; starting afresh"
        rm -rf build/rigidforge/linux/flatpak
    fi
    # Create first, so the file type goes into the generated files before the build
    # (``build --update`` refreshes the app code, not the desktop entry or the manifest).
    [ -d build/rigidforge/linux/flatpak ] || $BRIEFCASE create linux flatpak --no-input
    flatpak_document_type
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
    local root
    root=$(deb_root)
    if [ -z "$root" ]; then
        $BRIEFCASE create linux system "${target[@]}" --no-input
        root=$(deb_root)
    fi
    document_type "$root/usr/share" "$root/usr/share/applications/$APP_ID.desktop"
    $BRIEFCASE build linux system "${target[@]}" --update --update-requirements --no-input
    stamp ubuntu
    $BRIEFCASE package linux system "${target[@]}" --no-input --adhoc-sign
}

deb_root() {
    # The .deb's file tree, build/rigidforge/<vendor>/<codename>/rigidforge-<version>
    local dir
    for dir in build/rigidforge/*/*/rigidforge-"$VERSION"; do
        [ -d "$dir/usr/share/applications" ] && { echo "$dir"; return; }
    done
    return 0  # none yet (a fresh build): empty, not a failure that set -e would stop on
}

DOCKERFILE_STAMP="build/rigidforge/linux/appimage/.rigidforge-dockerfile"
APPDIR_BUILD="build/rigidforge/linux/appimage/RigidForge.AppDir"

appimage_config_hash() {
    # A hash of the AppImage settings that Briefcase bakes into the build folder's Dockerfile
    # at `create` only (`build --update` keeps the old one): the whole
    # [tool.briefcase.app.rigidforge.linux.appimage] table (manylinux, system_requires,
    # linuxdeploy_plugins, dockerfile_extra_content, ...) and the plain keys of its parent
    # [...linux] table; and the template the build folder is made from, defined here: its
    # pinned URL and commit and what appimage_template does to it (review of PR #12). Fails
    # loudly if pyproject.toml cannot be read.
    TEMPLATE_PIN="$TEMPLATE_URL@$TEMPLATE_COMMIT" TEMPLATE_STEPS="$(declare -f appimage_template)" \
        python3 - <<'PY' || { echo "package.sh: cannot read the AppImage settings from pyproject.toml" >&2; return 1; }
import hashlib, json, os, tomllib
linux = tomllib.load(open("pyproject.toml", "rb"))["tool"]["briefcase"]["app"]["rigidforge"]["linux"]
settings = {
    "appimage": linux["appimage"],
    "linux": {k: v for k, v in linux.items() if not isinstance(v, dict)},
    "template": [os.environ["TEMPLATE_PIN"], os.environ["TEMPLATE_STEPS"]],
}
print(hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest())
PY
}

appimage() {
    appimage_template
    fresh linux/appimage
    # Start the build folder afresh when the settings its Dockerfile was made from have
    # changed, so a changed, added or removed setting takes effect (review of PR #12).
    local config
    config=$(appimage_config_hash)
    if [ -d build/rigidforge/linux/appimage ]; then
        if [ ! -f "$DOCKERFILE_STAMP" ]; then
            echo "== linux/appimage: no stamp of the AppImage settings; starting afresh once"
            rm -rf build/rigidforge/linux/appimage
        elif [ "$(cat "$DOCKERFILE_STAMP")" != "$config" ]; then
            echo "== linux/appimage: the AppImage settings changed since the Dockerfile was made; starting afresh"
            rm -rf build/rigidforge/linux/appimage
        fi
    fi
    # The .rforge file type in the AppDir (PR #12): the desktop entry's MimeType=, which
    # linuxdeploy copies to the AppImage's own entry, and the MIME file and icons, which
    # the app registers for the user when it starts from a menu entry that runs it
    # (rigidforge.app.desktop.sync_file_type).
    [ -d "$APPDIR_BUILD" ] || $BRIEFCASE create linux appimage --no-input
    document_type "$APPDIR_BUILD/usr/share" "$APPDIR_BUILD/$APP_ID.desktop"
    $BRIEFCASE build linux appimage --update --update-requirements --no-input
    stamp linux/appimage
    echo "$config" > "$DOCKERFILE_STAMP"
    # No --adhoc-sign: Briefcase 0.4.7 does not sign AppImages (its package step only copies
    # the file to dist/), so the flag did nothing.
    $BRIEFCASE package linux appimage --no-input
    # The update information's .zsync file (issue #7), written by linuxdeploy beside the
    # AppImage; Briefcase copies only the AppImage to dist/. The name carries the build's
    # architecture, as the AppImage's does.
    local zsync
    zsync=$(compgen -G "build/rigidforge/linux/appimage/RigidForge-$VERSION-*.AppImage.zsync" || true)
    [ -n "$zsync" ] && [ "$(wc -l <<< "$zsync")" -eq 1 ] \
        || { echo "package.sh: expected one RigidForge-$VERSION-<arch>.AppImage.zsync from linuxdeploy" >&2; exit 1; }
    cp "$zsync" dist/
}

case "${1:-}" in
    deb) deb ;;
    appimage) appimage ;;
    flatpak) flatpak_bundle ;;
    run-deb) $BRIEFCASE run linux system --update --no-input ;;
    all) deb; appimage; flatpak_bundle ;;
    *) echo "usage: $0 {deb|appimage|flatpak|run-deb|all}" >&2; exit 2 ;;
esac
