"""Headless smoke test of an installed RigidForge package (M4 task 4).

    package_smoke.py OUT [PROJECT | sample]

Run with the package's own Python and paths (``scripts/vm-test.sh`` does this). It builds
the gripper fixture as a project in OUT, or uses a copy of PROJECT, or with ``sample`` a copy
of the sample project the package ships (``rigidforge.samples``; M4 task 6), exports URDF, MJCF, SDF
and USD, checks them (MuJoCo, USD, and ``gz sdf -k`` when Gazebo is installed), writes the
licence notices, and prints a SHA-256 manifest of the exports. Exports of the same project
from a package and from the source tree should be byte-identical.
"""

import hashlib
import shutil
import sys
from pathlib import Path


def main() -> int:
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    import rigidforge
    from rigidforge.app.notices import notices, notices_text
    from rigidforge.core.store import open_store
    from rigidforge.pipeline import (
        ProjectAssets,
        build_project,
        check_mjcf,
        check_sdf,
        check_usd,
        export_project,
    )
    from rigidforge.testing.step_fixtures import gripper_arm, write_step

    print("rigidforge", rigidforge.__version__, "from", Path(rigidforge.__file__).parent)
    project = out / "arm.rforge"
    if len(sys.argv) > 2:
        source = Path(sys.argv[2])
        if sys.argv[2] == "sample":
            from rigidforge.samples import HEXAPOD_LEG

            print("sample:", HEXAPOD_LEG)
            source = HEXAPOD_LEG
        if source.is_dir():
            shutil.copytree(source, project, ignore=shutil.ignore_patterns("cache", "*.lock"))
        else:
            shutil.copyfile(source, project)
    else:
        build_project(write_step(gripper_arm(), out / "gripper.step"), project)
    store = open_store(project)
    opened = store.open()
    export = out / "export"
    result = export_project(
        opened.loaded.model,
        ProjectAssets.of(opened, store),
        export,
        ("urdf", "mjcf", "sdf", "usd"),
        meshes=True,
        mesh_detail="coarse",
        name=store.name,
    )
    failed = 0
    checks = {
        "mjcf": lambda: check_mjcf(export / "arm.xml"),
        "usd": lambda: check_usd(export / "usd" / "arm.usda"),
        "sdf": lambda: check_sdf(export / "arm.sdf"),
    }
    for name, check in checks.items():
        try:
            error = check()
        except FileNotFoundError:
            print(f"check {name}: skipped (gz not installed)")
            continue
        print(f"check {name}: {'ok' if error is None else error}")
        failed += error is not None
    (out / "NOTICES.txt").write_text(notices_text(), encoding="utf-8")
    items = notices()
    missing = [n.name for n in items if not n.texts]
    print(f"notices: {len(items)} components, without a licence text: {missing or 'none'}")
    failed += bool(missing)
    names = {n.name.lower() for n in items}
    if not {"pyside6_essentials", "pyside6-essentials"} & names or "usd-core" not in names:
        print("notices: the bundled packages are not listed")  # stale or broken package
        failed += 1
    print(f"files: {len(result.written)}")
    for path in sorted(export.rglob("*")):
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            print(f"sha256 {digest} {path.relative_to(export)}")
    print("RESULT", "ok" if failed == 0 else f"{failed} failure(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
