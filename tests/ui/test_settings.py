"""Edit > Settings: stored per user, applied to the viewport, autosave and export."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from rigidforge.app.theme import ViewOptions
from rigidforge.core.model import JointType
from rigidforge.ui.joint_dialog import JointDefaults, JointDialog
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.property_panel import limits_for_type
from rigidforge.ui.settings import (
    Settings,
    SettingsDialog,
    load_settings,
    save_settings,
    settings_store,
)
from rigidforge.ui.style import PANELS, gnome_stylesheet, interface_font

pytestmark = pytest.mark.gui

CHANGED = Settings(
    view=ViewOptions(
        show_edges=False,
        edge_width=2.5,
        headlight=False,
        headlight_intensity=0.5,
        selection_style="outline",
        selection_colour=(1.0, 0.0, 0.0),
        tint=0.2,
        projection="orthographic",
        rotate_style="turntable",
        joint_glyph="axis",
    ),
    autosave_seconds=0,
    export_mesh_detail="coarse",
    export_urdf_visual_format="stl",
    joints=JointDefaults(
        revolute_deg=(-150.0, 150.0), prismatic_mm=(-5.0, 20.0), effort=0.6, velocity=6.1
    ),
    density=1270.0,
    workers=1,
    look="fusion",
    font="custom",
    font_family="Sans Serif",
    font_size=10.5,
)


def test_defaults_when_nothing_is_stored() -> None:
    assert load_settings() == Settings()


def test_save_and_load_round_trip() -> None:
    save_settings(CHANGED)
    assert load_settings() == CHANGED
    assert settings_store().fileName().endswith("RigidForge/rigidforge.ini")


def test_bad_stored_values_fall_back_to_the_defaults() -> None:
    store = settings_store()
    for key, value in {
        "view/show_edges": "maybe",
        "view/edge_width": "99",
        "view/headlight_intensity": "bright",
        "view/selection_style": "sparkles",
        "view/selection_colour": "not a colour",
        "autosave_seconds": -5,
        "export/mesh_detail": "ultra",
        "export/urdf_visual_format": "obj",
        "view/rotate_style": "spin",
        "joints/revolute_lower": 10,
        "joints/revolute_upper": -10,  # reversed: both fall back
        "joints/effort": "lots",
        "density": 0,
        "workers": 9999,
    }.items():
        store.setValue(key, value)
    store.sync()
    assert load_settings(QSettings(store.fileName(), QSettings.Format.IniFormat)) == Settings()


def test_dialog_shows_and_returns_the_settings(qtbot: QtBot) -> None:
    dialog = SettingsDialog(CHANGED)
    qtbot.addWidget(dialog)
    assert dialog.settings() == CHANGED
    assert not dialog.intensity.isEnabled() and not dialog.tint.isEnabled()
    assert dialog.autosave.text() == "Never"
    dialog.set_settings(Settings())
    assert dialog.settings() == Settings()
    assert dialog.intensity.isEnabled() and dialog.tint.isEnabled()


def test_settings_action_applies_and_keeps_the_choice(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    action = window.findChild(type(window.export_action), "action_settings")
    assert action is not None and action.shortcut().toString() == "Ctrl+,"
    monkeypatch.setattr(MainWindow, "choose_settings", lambda self, settings: CHANGED)
    action.trigger()
    assert window.settings == CHANGED
    assert window.viewport.options == CHANGED.view
    assert not window.viewport.headlight.on
    assert not window.files.timer.isActive()  # autosave off
    assert window.viewport.rotate_style == "turntable"
    assert window.viewport.plotter.camera.parallel_projection
    assert window.properties.joint_defaults == CHANGED.joints
    assert window.properties.default_density == 1270.0
    assert window.worker.max_workers == 1
    app = QApplication.instance()
    assert isinstance(app, QApplication) and app.styleSheet() == PANELS  # plain Fusion look
    assert app.font().family() == "Sans Serif" and app.font().pointSizeF() == 10.5
    assert load_settings() == CHANGED
    defaults = window.exporter.default_settings()
    assert (defaults.mesh_detail, defaults.urdf_visual_format) == ("coarse", "stl")
    window.apply_settings(Settings())
    assert app.styleSheet() == gnome_stylesheet(app.palette())
    assert app.font() == interface_font("desktop", "", 0.0)  # back to the desktop's font
    assert window.files.timer.isActive() and window.files.timer.interval() == 30_000


def test_a_new_window_starts_with_the_stored_settings(qtbot: QtBot) -> None:
    save_settings(CHANGED)
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.settings == CHANGED and window.viewport.options == CHANGED.view


def test_joint_defaults_give_si_limits() -> None:
    defaults = CHANGED.joints
    revolute = defaults.limits(JointType.REVOLUTE)
    assert revolute is not None
    assert (revolute.lower, revolute.upper) == pytest.approx((-2.618, 2.618), abs=1e-3)
    assert (revolute.effort, revolute.velocity) == (0.6, 6.1)
    prismatic = defaults.limits(JointType.PRISMATIC)
    assert prismatic is not None and (prismatic.lower, prismatic.upper) == pytest.approx(
        (-0.005, 0.02)
    )
    assert defaults.limits(JointType.FIXED) is None
    assert defaults.limits(JointType.CONTINUOUS) is None


def test_a_type_change_takes_the_default_range_and_keeps_effort() -> None:
    current = JointDefaults().limits(JointType.REVOLUTE)
    assert current is not None
    current = current.model_copy(update={"effort": 3.0})
    limits = limits_for_type(JointType.PRISMATIC, current, CHANGED.joints)
    assert limits is not None
    assert (limits.lower, limits.upper) == pytest.approx((-0.005, 0.02))
    assert (limits.effort, limits.velocity) == (3.0, 1.0)
    fresh = limits_for_type(JointType.REVOLUTE, None, CHANGED.joints)
    assert fresh is not None and (fresh.effort, fresh.velocity) == (0.6, 6.1)


def test_joint_dialog_starts_from_the_defaults(qtbot: QtBot) -> None:
    import uuid

    dialog = JointDialog(
        (uuid.uuid4(), "a"),
        (uuid.uuid4(), "b"),
        "face",
        "face",
        "coaxial",
        "j",
        None,
        CHANGED.joints,
    )
    qtbot.addWidget(dialog)
    assert (dialog.lower_spin.value(), dialog.upper_spin.value()) == (-150.0, 150.0)
    assert (dialog.effort.value(), dialog.velocity.value()) == (0.6, 6.1)
    dialog.type_box.setCurrentIndex(dialog.type_box.findData(JointType.PRISMATIC))
    assert (dialog.lower_spin.value(), dialog.upper_spin.value()) == (-5.0, 20.0)


def test_dialog_orders_a_reversed_range(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog.revolute[0].setValue(45.0)
    dialog.revolute[1].setValue(-30.0)
    assert dialog.settings().joints.revolute_deg == (-30.0, 45.0)
    assert dialog.workers.text().startswith("Automatic")


def test_r_is_a_second_key_for_reset_camera(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    action = window.findChild(type(window.export_action), "action_reset_camera")
    assert action is not None
    assert [k.toString() for k in action.shortcuts()] == ["Home", "R"]


def test_an_old_orthographic_tick_still_means_orthographic() -> None:
    store = settings_store()
    store.setValue("view/parallel_projection", True)
    store.sync()
    assert load_settings().view.projection == "orthographic"
    store.setValue("view/parallel_projection", False)
    store.sync()
    assert load_settings().view.projection == "ortho_faces"  # the default


def test_dialog_offers_three_projections(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    assert dialog.projection.count() == 3
    assert dialog.settings().view.projection == "ortho_faces"
    dialog.projection.setCurrentIndex(dialog.projection.findData("perspective"))
    assert dialog.settings().view.projection == "perspective"


def test_the_custom_font_fields_follow_the_choice(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    assert dialog.font_choice.currentData() == "desktop"
    assert dialog.font_choice.currentText().startswith("Desktop font (")
    assert not dialog.font_family.isEnabled() and not dialog.font_size.isEnabled()
    dialog.font_choice.setCurrentIndex(dialog.font_choice.findData("custom"))
    assert dialog.font_family.isEnabled() and dialog.font_size.isEnabled()
    chosen = dialog.settings()
    assert (chosen.font, chosen.font_family, chosen.font_size) == ("custom", "Sans Serif", 9.0)
    dialog.font_size.setValue(12.0)
    dialog.font_choice.setCurrentIndex(dialog.font_choice.findData("desktop"))
    assert dialog.settings() == Settings()  # the stored custom font is kept as it was
