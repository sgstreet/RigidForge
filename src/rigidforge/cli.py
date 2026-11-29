"""Command line interface: ``rforge build``, ``rforge export`` and ``rforge validate`` (M1 task 12),
and ``rforge licences`` (M4 task 3).

Exit codes: 0 success, 1 the model or input has errors, 2 bad usage (argparse).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from rigidforge.core.project import ProjectError, check_assets, load_project
from rigidforge.core.validation import Severity, validate
from rigidforge.pipeline import (
    DEFAULT_DENSITY,
    DEFAULT_URDF_VISUAL_FORMAT,
    MESH_DETAILS,
    URDF_VISUAL_FORMATS,
    BuildError,
    BuildSpec,
    build_project,
    compute_link_masses,
    export_project,
    load_spec,
)

Format = Literal["urdf", "mjcf", "sdf", "usd"]
_FORMATS: tuple[Format, ...] = ("urdf", "mjcf", "sdf", "usd")


def _mesh_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--meshes", action="store_true", help="write visual and collision meshes to <out>/meshes"
    )
    parser.add_argument(
        "--urdf-meshes",
        choices=URDF_VISUAL_FORMATS,
        default=DEFAULT_URDF_VISUAL_FORMAT,
        help="URDF visual meshes: dae_link (one COLLADA per link, with each part's colour; "
        "the default), dae (one COLLADA per part) or stl; MJCF and collisions are always STL",
    )
    parser.add_argument(
        "--mesh-detail",
        choices=tuple(MESH_DETAILS),
        default="medium",
        help="STEP mesh tessellation: fine (0.1 mm, 0.3 rad, as the viewport), medium "
        "(0.25 mm, 0.5 rad, about half the triangles) or coarse (1 mm, 0.8 rad)",
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rforge", description="RigidForge headless tools.")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="import a STEP or mesh file, save a project, export")
    build.add_argument("input", type=Path, help="STEP (.step/.stp) or mesh (.stl/.obj/.dae/.3mf)")
    build.add_argument("--out", type=Path, required=True, help="output directory")
    build.add_argument("--spec", type=Path, help="JSON build spec (links, joints, densities)")
    build.add_argument(
        "--project", type=Path, help="project directory (default: <out>/<input stem>.rforge)"
    )
    build.add_argument(
        "--density", type=float, help=f"default density in kg/m3 (default {DEFAULT_DENSITY:g})"
    )
    build.add_argument("--scale-to-si", type=float, help="metres per file unit, overrides the file")
    build.add_argument("--format", action="append", choices=_FORMATS, help="default: all")
    _mesh_arguments(build)

    export = sub.add_parser("export", help="export URDF, MJCF, SDF and USD from a saved project")
    export.add_argument("project", type=Path)
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--format", action="append", choices=_FORMATS, help="default: all")
    _mesh_arguments(export)

    check = sub.add_parser("validate", help="validate a saved project")
    check.add_argument("project", type=Path)

    licences = sub.add_parser("licences", help="print the third-party licence notices")
    licences.add_argument("--out", type=Path, help="write them to this file instead")
    return parser


def _formats(chosen: list[Format] | None) -> list[Format]:
    return list(dict.fromkeys(chosen)) if chosen else list(_FORMATS)


def _cmd_build(args: argparse.Namespace) -> int:
    source: Path = args.input
    out: Path = args.out
    spec = load_spec(args.spec) if args.spec else BuildSpec()
    if args.density is not None:
        spec.density = args.density
    if args.scale_to_si is not None:
        spec.scale_to_si = args.scale_to_si
    project: Path = args.project or out / f"{source.stem}.rforge"
    model = build_project(source, project, spec)
    result = export_project(
        model,
        project,
        out,
        _formats(args.format),
        meshes=args.meshes,
        urdf_visual_format=args.urdf_meshes,
        mesh_detail=args.mesh_detail,
    )
    print(f"project: {project}")
    for path in result.written:
        print(f"wrote {path}")
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    loaded = load_project(args.project)
    result = export_project(
        loaded.model,
        args.project,
        args.out,
        _formats(args.format),
        meshes=args.meshes,
        urdf_visual_format=args.urdf_meshes,
        mesh_detail=args.mesh_detail,
    )
    for path in result.written:
        print(f"wrote {path}")
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    loaded = load_project(args.project)
    for warning in loaded.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    problems = 0
    for issue in validate(loaded.model).issues:
        label = "error" if issue.severity is Severity.ERROR else "warning"
        print(f"{label}: {issue.code}: {issue.message}")
        problems += issue.severity is Severity.ERROR
    for asset in check_assets(loaded.model, args.project):
        print(f"error: asset {asset.asset!r} of part {asset.part_name!r}: {asset.problem}")
        problems += 1
    if problems == 0:
        try:
            compute_link_masses(loaded.model, args.project)
        except BuildError as exc:
            print(f"error: mass properties: {exc}")
            problems += 1
    print("ok" if problems == 0 else f"{problems} error(s)")
    return 0 if problems == 0 else 1


def _cmd_licences(args: argparse.Namespace) -> int:
    from rigidforge.app.notices import notices_text

    text = notices_text()
    if args.out is None:
        sys.stdout.write(text)
    else:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    commands = {
        "build": _cmd_build,
        "export": _cmd_export,
        "validate": _cmd_validate,
        "licences": _cmd_licences,
    }
    try:
        return commands[args.command](args)
    except (BuildError, ProjectError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
