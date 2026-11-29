"""Third-party licence notices for what RigidForge ships (M4 task 3).

The packages (``.deb``, AppImage) bundle every Python dependency, so their licences must
travel with the app. Most wheels carry their licence files in their ``.dist-info``; the few
that do not (PySide6 and shiboken6, cadquery-ocp-novtk with Open CASCADE Technology,
PyOpenGL) get texts shipped in ``licence_texts/``, fetched from the projects' own sources
(design doc section 6, item 17). The notices are built at run time from the installed
distributions, so they always match what is bundled; ``rforge licences`` prints them and
the GUI's About box (task 7) shows them.
"""

from __future__ import annotations

import os
import re
import sysconfig
from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

TEXTS = Path(__file__).parent / "licence_texts"

PROJECT = "rigidforge"
PROJECT_URL = "https://github.com/sgstreet/RigidForge"

_LICENCE_FILE = re.compile(r"^(licen[cs]e|copying|notice|authors)", re.IGNORECASE)
_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


@dataclass(frozen=True)
class Supplement:
    """Licence information for a wheel that ships no licence files of its own."""

    licence: str
    texts: tuple[str, ...]
    note: str = ""


_QT_NOTE = (
    "Qt and Qt for Python are used under the GNU LGPL version 3. They are dynamically "
    "linked shared libraries in the PySide6 and shiboken6 folders of the installed app and "
    "can be replaced with compatible builds of your own. Their source code is available "
    "from https://download.qt.io/official_releases/QtForPython/ and https://code.qt.io."
)

SUPPLEMENTS: dict[str, Supplement] = {
    "pyside6-essentials": Supplement("LGPL-3.0-only", ("lgpl-3.0.txt", "gpl-3.0.txt"), _QT_NOTE),
    "shiboken6": Supplement("LGPL-3.0-only", ("lgpl-3.0.txt", "gpl-3.0.txt"), _QT_NOTE),
    "cadquery-ocp-novtk": Supplement(
        "Apache-2.0 (OCP); LGPL-2.1-only WITH OCCT-exception-1.0 (Open CASCADE Technology)",
        ("ocp-apache-2.0.txt", "occt-lgpl-2.1.txt", "occt-lgpl-exception-1.0.txt"),
        "Open CASCADE Technology is dynamically linked (cadquery_ocp_novtk.libs) and can be "
        "replaced; its source code is available from https://github.com/Open-Cascade-SAS/OCCT.",
    ),
    "cadquery-ocp-proxy": Supplement("Apache-2.0", ("ocp-apache-2.0.txt",)),
    "pyopengl": Supplement("BSD-style (PyOpenGL licence)", ("pyopengl.txt",)),
}


@dataclass(frozen=True)
class Notice:
    """One shipped component: its licence and the licence texts that go with it."""

    name: str
    version: str
    licence: str
    texts: tuple[tuple[str, str], ...]  # (file name, text)
    note: str = ""


def normalise(name: str) -> str:
    """A distribution name in its normal form (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(requirement: str) -> str | None:
    match = _NAME.match(requirement)
    return normalise(match.group(1)) if match else None


def _shipped(installed: dict[str, metadata.Distribution]) -> list[metadata.Distribution]:
    """The distributions RigidForge ships.

    In a development install, the dependency closure of ``rigidforge`` with its ``gui``
    extra (so test and lint tools are left out). A Briefcase bundle writes its own
    ``rigidforge`` metadata without requirements, in ``app/``, and installs every
    dependency in the ``app_packages/`` folder beside it: there it is every distribution in
    that folder (the ``.deb`` also sees the system's own Python packages, which it does not
    ship).
    """
    root = installed.get(PROJECT)
    if root is None:
        return list(installed.values())
    if not root.requires:
        packages = Path(str(root.locate_file(""))).resolve().parent / "app_packages"
        return [
            d
            for name, d in installed.items()
            if name != PROJECT and Path(str(d.locate_file(""))).resolve() == packages
        ]
    seen: dict[str, metadata.Distribution] = {}
    todo: list[tuple[metadata.Distribution, bool]] = [(root, True)]
    while todo:
        dist, is_root = todo.pop()
        for requirement in dist.requires or []:
            requirement_name, _, marker = requirement.partition(";")
            if "extra" in marker and not (is_root and "gui" in marker):
                continue
            name = _requirement_name(requirement_name)
            if name is None or name in seen or name not in installed:
                continue
            seen[name] = installed[name]
            todo.append((installed[name], False))
    return list(seen.values())


def _licence(dist: metadata.Distribution) -> str:
    meta = dist.metadata
    expression = meta.get("License-Expression")
    if expression:
        return expression
    text = (meta.get("License") or "").strip()
    if text and "\n" not in text and len(text) <= 80:
        return text
    classifiers = [
        c.removeprefix("License :: ").removeprefix("OSI Approved :: ")
        for c in meta.get_all("Classifier") or []
        if c.startswith("License ::")
    ]
    if classifiers:
        return "; ".join(classifiers)
    return "see the licence text"


def _licence_files(dist: metadata.Distribution) -> list[tuple[str, str]]:
    texts: list[tuple[str, str]] = []
    for file in dist.files or []:
        parts = [str(part) for part in file.parts]
        if len(parts) < 2 or not parts[0].endswith(".dist-info"):
            continue
        in_licences = len(parts) > 2 and parts[1] in ("licenses", "license_files")
        if not (in_licences or _LICENCE_FILE.match(parts[-1])):
            continue
        path = Path(str(dist.locate_file(file)))
        if path.is_file():
            texts.append(("/".join(parts[1:]), path.read_text(encoding="utf-8", errors="replace")))
    return texts


def _shipped_texts(names: Iterable[str]) -> tuple[tuple[str, str], ...]:
    return tuple((name, (TEXTS / name).read_text(encoding="utf-8")) for name in names)


def notice_for(dist: metadata.Distribution) -> Notice:
    """The notice for one installed distribution."""
    name = dist.metadata["Name"]
    supplement = SUPPLEMENTS.get(normalise(name))
    texts = tuple(_licence_files(dist))
    if supplement is not None:
        return Notice(
            name,
            dist.version,
            supplement.licence,
            texts + _shipped_texts(supplement.texts),
            supplement.note,
        )
    return Notice(name, dist.version, _licence(dist), texts)


def python_notice() -> Notice | None:
    """The Python runtime's own licence, when its ``LICENSE.txt`` is beside the stdlib (the
    AppImage's bundled Python); a system Python's licence is in its own package."""
    path = Path(sysconfig.get_paths()["stdlib"]) / "LICENSE.txt"
    if not path.is_file():
        return None
    version = sysconfig.get_python_version()
    return Notice("Python", version, "PSF-2.0", (("LICENSE.txt", path.read_text("utf-8")),))


def bundled_libraries() -> list[str]:
    """System libraries an AppImage carries beside the wheels (``$APPDIR/usr/lib``)."""
    appdir = os.environ.get("APPDIR")
    if not appdir:
        return []
    lib = Path(appdir) / "usr" / "lib"
    return sorted(p.name for p in lib.glob("*.so*")) if lib.is_dir() else []


def notices() -> list[Notice]:
    """Every shipped component's notice, sorted by name, Python first when bundled."""
    installed: dict[str, metadata.Distribution] = {}
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name:
            installed.setdefault(normalise(name), dist)
    found = sorted((notice_for(d) for d in _shipped(installed)), key=lambda n: n.name.lower())
    runtime = python_notice()
    return ([runtime] if runtime else []) + found


def notices_text(items: list[Notice] | None = None, libraries: list[str] | None = None) -> str:
    """The full notices as plain text: a summary table, then each licence text."""
    items = notices() if items is None else items
    libraries = bundled_libraries() if libraries is None else libraries
    out = [
        "RigidForge third-party notices",
        "",
        f"RigidForge is licensed under the Mozilla Public License 2.0 ({PROJECT_URL}).",
        "It includes the following components under their own licences.",
        "",
    ]
    width = max((len(n.name) for n in items), default=4)
    out += [f"  {n.name:<{width}}  {n.version:<12}  {n.licence}" for n in items]
    if libraries:
        out += [
            "",
            "Shared libraries in the AppImage's usr/lib. Most are copies of the libraries of",
            "the packages above (Qt, VTK, OCCT, USD and their dependencies); the rest are",
            "system libraries from the build image (manylinux_2_34, AlmaLinux 9), each under",
            "its own open-source licence, with source in the AlmaLinux source packages at",
            "https://vault.almalinux.org:",
            "",
        ]
        out += [f"  {name}" for name in libraries]
    for n in items:
        out += ["", "=" * 78, f"{n.name} {n.version}: {n.licence}", "=" * 78]
        if n.note:
            out += ["", n.note]
        if not n.texts:
            out += ["", "(No licence file is included with this package.)"]
        for file, text in n.texts:
            out += ["", f"--- {file} ---", "", text.rstrip()]
    return "\n".join(out) + "\n"
