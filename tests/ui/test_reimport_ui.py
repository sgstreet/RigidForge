"""File > Re-import Source File and Refresh From Source File (M3 task 5), headless."""

from dataclasses import replace
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.model import RobotModel
from rigidforge.core.reimport import parts_of_asset
from rigidforge.testing.step_fixtures import FixtureSpec, Placement, gripper_arm, write_step
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.reimport import DELETE, KEEP, ReimportChoice, ReimportDialog

pytestmark = pytest.mark.gui


def _moved_tip() -> FixtureSpec:
    base = gripper_arm()
    wrist = base.assembly("wrist")
    comps = tuple(
        replace(c, placement=Placement((125.0, 0.0, 3.0))) if c.name == "tip_1" else c
        for c in wrist.components
        if c.name != "finger_1"
    )
    return replace(
        base, assemblies=(replace(wrist, components=comps), base.assembly("gripper_arm"))
    )


def _window(qtbot: QtBot, tmp_path: Path) -> tuple[MainWindow, list[tuple[str, str]], Path]:
    source = tmp_path / "cad" / "gripper.step"
    source.parent.mkdir()
    write_step(gripper_arm(), source)
    window = MainWindow()
    asked: list[tuple[str, str]] = []

    def ask(title: str, text: str, choices: list[str]) -> str:
        asked.append((title, text))
        return choices[-1]

    window.ask = ask  # type: ignore[method-assign]
    qtbot.addWidget(window)
    window.import_step(source)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    ids = [p.id for p in window.document.model.parts]

    def make(model: RobotModel) -> None:
        edits.make_link_from_parts(model, ids, "arm")

    window.document.execute("link", make)
    assert window.files.save_as(tmp_path / "arm")
    return window, asked, source


def test_reimport_through_the_menu(qtbot: QtBot, tmp_path: Path) -> None:
    window, asked, source = _window(qtbot, tmp_path)
    doc = window.document
    asset = doc.model.parts[0].source.asset
    assert not window.reimport_action.isEnabled()  # nothing selected
    window.selection.set({doc.model.links[0].id})  # a link stands for its parts
    assert window.reimport_action.isEnabled() and window.refresh_action.isEnabled()
    assert window.reimport_action.shortcut().toString() == "Ctrl+Shift+I"

    changed = write_step(_moved_tip(), tmp_path / "cad" / "gripper-v2.step")
    starts: list[Path | None] = []
    plans: list[object] = []
    window.choose_reimport_file = lambda start: starts.append(start) or changed  # type: ignore[method-assign]

    def choose(plan: object) -> ReimportChoice:
        plans.append(plan)
        return ReimportChoice(delete={("wrist_1", "finger_1")})

    window.choose_reimport = choose  # type: ignore[method-assign]
    window.reimport_action.trigger()
    assert window.reimporter.job is not None
    qtbot.waitUntil(lambda: window.reimporter.job is None, timeout=60_000)
    assert starts == [source.resolve()] and len(plans) == 1
    assert not parts_of_asset(doc.model, asset) and len(doc.model.parts) == 4  # finger deleted
    assert "Re-imported gripper-v2.step: 4 parts updated, 0 added, 1 deleted" in (
        window.log_view.toPlainText()
    )
    doc.undo_stack.undo()
    assert len(parts_of_asset(doc.model, asset)) == 5

    # Refresh re-reads the original path: overwrite it with the changed file
    source.write_bytes(changed.read_bytes())
    window.selection.set({doc.model.parts[0].id})
    window.choose_reimport = lambda plan: ReimportChoice()  # type: ignore[method-assign]
    window.refresh_action.trigger()
    qtbot.waitUntil(lambda: window.reimporter.job is None, timeout=60_000)
    assert len(parts_of_asset(doc.model, asset)) == 1  # the orphan kept on the old file
    source.unlink()
    window.selection.set({doc.model.parts[0].id})
    assert window.reimporter.refresh(doc.model.parts[0].source.asset) is None
    assert asked[-1][0] == "Refresh From Source File"
    window.close()


def test_report_dialog(qtbot: QtBot, tmp_path: Path) -> None:
    from rigidforge.app.reimport import ReimportPlan, plan_reimport
    from rigidforge.jobs import load_step

    window, _asked, _source = _window(qtbot, tmp_path)
    doc = window.document
    changed = write_step(_moved_tip(), tmp_path / "cad" / "v2.step")
    plan = plan_reimport(doc, doc.model.parts[0].source.asset, load_step(changed), changed)
    assert isinstance(plan, ReimportPlan)
    dialog = ReimportDialog(plan)
    qtbot.addWidget(dialog)
    assert dialog.table.rowCount() == 1  # the moved tip
    combo = dialog.orphans[("wrist_1", "finger_1")]
    assert [combo.itemData(i) for i in range(combo.count())] == [KEEP, DELETE]  # no new pieces
    assert dialog.choice() == ReimportChoice()
    combo.setCurrentIndex(1)
    assert dialog.choice().delete == {("wrist_1", "finger_1")}
    window.close()


def _reopen(qtbot: QtBot, project: Path, answer: str) -> tuple[MainWindow, list[str], list[object]]:
    window = MainWindow()
    asked: list[str] = []
    plans: list[object] = []

    def ask(title: str, text: str, choices: list[str]) -> str:
        asked.append(title)
        return answer if answer in choices else choices[-1]

    def choose(plan: object) -> ReimportChoice:
        plans.append(plan)
        return ReimportChoice()

    window.ask = ask  # type: ignore[method-assign]
    window.choose_reimport = choose  # type: ignore[method-assign]
    qtbot.addWidget(window)
    assert window.files.open(project)
    qtbot.waitUntil(lambda: not window.source_checker.jobs, timeout=60_000)
    return window, asked, plans


def test_a_source_changed_in_cad_is_offered_on_open(qtbot: QtBot, tmp_path: Path) -> None:
    from rigidforge.ui.reimport import LATER, REIMPORT_NOW

    window, _asked, source = _window(qtbot, tmp_path)
    asset = window.document.model.parts[0].source.asset
    window.close()
    write_step(_moved_tip(), source)  # edited in CAD after import

    later, asked, plans = _reopen(qtbot, tmp_path / "arm.rforge", LATER)
    assert "Source Files Changed" in asked
    assert "gripper.step: 1 changed, 1 gone, 0 new" in later.log_view.toPlainText()
    assert not plans and len(parts_of_asset(later.document.model, asset)) == 5
    later.close()

    now, asked, plans = _reopen(qtbot, tmp_path / "arm.rforge", REIMPORT_NOW)
    qtbot.waitUntil(lambda: bool(plans) and now.reimporter.job is None, timeout=60_000)
    assert len(parts_of_asset(now.document.model, asset)) == 1  # the kept orphan
    now.close()
