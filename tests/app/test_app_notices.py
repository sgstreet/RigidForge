"""Third-party licence notices (M4 task 3), headless."""

from pathlib import Path

import pytest

from rigidforge.app import notices
from rigidforge.app.notices import SUPPLEMENTS, Notice, normalise, notices_text
from rigidforge.cli import main

ROOT = Path(__file__).parent.parent.parent


def test_every_shipped_dependency_has_a_licence_text() -> None:
    found = {normalise(n.name): n for n in notices.notices()}
    # the direct dependencies and the gui extra are all there; dev tools are not
    for name in (
        "numpy",
        "cadquery-ocp-novtk",
        "usd-core",
        "mujoco",
        "pyside6-essentials",
        "shiboken6",
        "vtk",
        "pyvistaqt",
    ):
        assert name in found, name
    assert "pytest" not in found and "ruff" not in found
    missing = [n.name for n in found.values() if not n.texts]
    assert missing == []
    assert "TOST" in found["usd-core"].licence
    qt = found["pyside6-essentials"]
    assert qt.licence == "LGPL-3.0-only" and "replaced" in qt.note
    assert [f for f, _ in qt.texts] == ["lgpl-3.0.txt", "gpl-3.0.txt"]
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in qt.texts[0][1]


def test_shipped_texts_exist() -> None:
    for supplement in SUPPLEMENTS.values():
        for name in supplement.texts:
            assert (notices.TEXTS / name).stat().st_size > 500 or "exception" in name


def test_text_layout_and_bundled_libraries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    item = Notice("demo", "1.0", "MIT", (("LICENSE", "MIT text"),), "a note")
    text = notices_text([item], ["libfoo.so.1"])
    assert "Mozilla Public License 2.0" in text
    assert "demo  1.0" in text and "libfoo.so.1" in text
    assert text.index("a note") < text.index("MIT text")
    assert "usr/lib" not in notices_text([item], [])
    lib = tmp_path / "usr" / "lib"
    lib.mkdir(parents=True)
    (lib / "libbar.so.2").write_bytes(b"")
    monkeypatch.setenv("APPDIR", str(tmp_path))
    assert notices.bundled_libraries() == ["libbar.so.2"]
    monkeypatch.delenv("APPDIR")
    assert notices.bundled_libraries() == []


def test_cli_writes_the_notices(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "NOTICES.txt"
    assert main(["licences", "--out", str(out)]) == 0
    text = out.read_text()
    assert text.startswith("RigidForge third-party notices")
    assert "Open CASCADE exception" in text
    assert str(out) in capsys.readouterr().out
