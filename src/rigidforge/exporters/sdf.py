"""SDF exporter: a pure function from a ``RobotModel`` to SDFormat bytes (M3 task 2).

The SDF is generated directly from the internal model (never derived from URDF; the
``gz sdf`` converter and the unrelated PyPI ``sdformat`` package are not used). SI units and
radians throughout. Inputs the model does not hold are passed in, as for the URDF and MJCF
exporters: per-link mass properties and mesh references.

Mapping (SDF 1.12, the newest version Gazebo Jetty's ``gz sdf -k`` accepts):

* one ``<model>``; its root link is fixed to the world by a ``fixed`` joint, as the MJCF
  export puts the root body in ``<worldbody>``. Root placements are not exported, as in
  URDF and MJCF;
* a joint's ``<pose relative_to="<parent link>">`` is its origin; the child link's
  ``<pose relative_to="<joint>"/>`` puts the child frame on the joint frame (the exporters'
  shared ``to_joint_frames`` makes each child anchor the identity first). Poses are written as
  quaternions (``rotation_format="quat_xyzw"``), which are exact;
* the axis is in the joint frame (SDF's default), with ``<limit>`` and ``<dynamics>``;
* ``<inertial>``: CoM pose and the full tensor about the CoM (``ixx ixy ixz iyy iyz izz``);
* loop constraints become extra joints closing the loop: ``ball`` for a connect constraint,
  ``fixed`` for a weld, placed at the constraint's frame on its first link.

In SDF links, joints and frames of a model share one namespace, and ``world`` and names
starting or ending with ``__`` are reserved, so such clashes are refused with a clear message.
Mass properties are checked as for MJCF, because simulators misbehave on invalid inertia.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

import numpy as np
from lxml import etree
from lxml.etree import _Element as Element  # pyright: ignore[reportPrivateUsage]

from rigidforge.core.geometry import Pose
from rigidforge.core.inertia import InertiaProblem
from rigidforge.core.model import Joint, JointType, Link, LoopConstraintType, RobotModel
from rigidforge.core.validation import validate
from rigidforge.exporters.common import MeshRef, format_number, to_joint_frames
from rigidforge.physics.inertia import MassProperties

__all__ = ["SDF_VERSION", "SdfExport", "SdfExportError", "export_sdf"]

SDF_VERSION = "1.12"
_JOINT_TYPES = {
    JointType.REVOLUTE: "revolute",
    JointType.CONTINUOUS: "continuous",
    JointType.PRISMATIC: "prismatic",
    JointType.FIXED: "fixed",
}
_RESERVED = "world"


class SdfExportError(ValueError):
    """The model cannot be written as SDF."""


@dataclass(frozen=True, slots=True)
class SdfExport:
    """The result: file name to content, and non-fatal notes."""

    files: dict[str, bytes]
    warnings: tuple[str, ...] = ()


def _num(x: float) -> str:
    try:
        return format_number(x)
    except ValueError as exc:
        raise SdfExportError(str(exc)) from exc


def _vec(v: Sequence[float]) -> str:
    return " ".join(_num(float(x)) for x in v)


def _text(parent: Element, tag: str, value: str) -> Element:
    el = etree.SubElement(parent, tag)
    el.text = value
    return el


def _pose(parent: Element, pose: Pose | None = None, relative_to: str | None = None) -> None:
    """A ``<pose>`` (``x y z qx qy qz qw``); identity poses only to set ``relative_to``."""
    identity = pose is None or (not any(pose.xyz) and tuple(pose.quat) == (1.0, 0.0, 0.0, 0.0))
    if identity and relative_to is None:
        return
    attrs: dict[str, str] = {}
    if relative_to is not None:
        attrs["relative_to"] = relative_to
    el = etree.SubElement(parent, "pose", attrs)
    if not identity and pose is not None:
        w, x, y, z = pose.quat
        el.set("rotation_format", "quat_xyzw")
        el.text = _vec((*pose.xyz, x, y, z, w))


def _inertial(link_el: Element, link: Link, props: MassProperties) -> None:
    problems = [p for p in props.problems() if p is not InertiaProblem.EXTREME_RATIO]
    if problems:
        raise SdfExportError(
            f"link {link.name!r}: invalid mass properties ({', '.join(str(p) for p in problems)})"
        )
    el = etree.SubElement(link_el, "inertial")
    _pose(el, Pose(xyz=props.com_tuple))
    _text(el, "mass", _num(props.mass))
    inertia = etree.SubElement(el, "inertia")
    i = props.inertia
    for tag, value in (
        ("ixx", i[0, 0]),
        ("ixy", i[0, 1]),
        ("ixz", i[0, 2]),
        ("iyy", i[1, 1]),
        ("iyz", i[1, 2]),
        ("izz", i[2, 2]),
    ):
        _text(inertia, tag, _num(float(value)))


def _geometry(link_el: Element, tag: str, refs: Sequence[MeshRef]) -> None:
    for n, ref in enumerate(refs):
        el = etree.SubElement(link_el, tag, name=f"{tag}_{n}")
        _pose(el, ref.origin)
        mesh = etree.SubElement(etree.SubElement(el, "geometry"), "mesh")
        _text(mesh, "uri", ref.uri)
        if tag == "visual" and ref.rgba is not None:
            material = etree.SubElement(el, "material")
            _text(material, "ambient", _vec(ref.rgba))
            _text(material, "diffuse", _vec(ref.rgba))


def _link(
    link: Link,
    joint: Joint | None,
    props: MassProperties | None,
    visuals: Sequence[MeshRef],
    collisions: Sequence[MeshRef],
) -> Element:
    if props is None:
        raise SdfExportError(f"link {link.name!r}: no mass properties supplied")
    el = etree.Element("link", name=link.name)
    if joint is not None:
        _pose(el, relative_to=joint.name)
    _inertial(el, link, props)
    _geometry(el, "visual", visuals)
    _geometry(el, "collision", collisions)
    return el


def _joint(model: RobotModel, joint: Joint) -> Element:
    el = etree.Element("joint", name=joint.name, type=_JOINT_TYPES[joint.type])
    parent = model.link(joint.parent).name
    _pose(el, joint.origin, relative_to=parent)
    _text(el, "parent", parent)
    _text(el, "child", model.link(joint.child).name)
    if joint.type is JointType.FIXED:
        return el
    axis_el = etree.SubElement(el, "axis")
    axis = np.asarray(joint.axis, dtype=np.float64)
    _text(axis_el, "xyz", _vec((axis / np.linalg.norm(axis)).tolist()))
    lim = joint.limits
    if joint.type in (JointType.REVOLUTE, JointType.PRISMATIC) and lim is None:
        raise SdfExportError(f"joint {joint.name!r}: a {joint.type} joint needs limits")
    if lim is not None:
        limit = etree.SubElement(axis_el, "limit")
        if joint.type is not JointType.CONTINUOUS:
            _text(limit, "lower", _num(lim.lower))
            _text(limit, "upper", _num(lim.upper))
        if lim.effort is not None:
            _text(limit, "effort", _num(lim.effort))
        if lim.velocity is not None:
            _text(limit, "velocity", _num(lim.velocity))
    if joint.dynamics is not None:
        dynamics = etree.SubElement(axis_el, "dynamics")
        _text(dynamics, "damping", _num(joint.dynamics.damping))
        _text(dynamics, "friction", _num(joint.dynamics.friction))
    return el


def _check_names(model: RobotModel, extra: Sequence[str]) -> None:
    """Links, joints and loop joints share one namespace in an SDF model."""
    names = [
        *(link.name for link in model.links),
        *(joint.name for joint in model.joints),
        *(c.name for c in model.loop_constraints),
        *extra,
    ]
    seen: set[str] = set()
    for name in names:
        if name == _RESERVED or name.startswith("__") or name.endswith("__"):
            raise SdfExportError(f"{name!r} is a reserved name in SDF; rename it")
        if name in seen:
            raise SdfExportError(
                f"{name!r} names more than one link, joint or loop constraint; SDF needs "
                "every name in a model to be unique, so rename one"
            )
        seen.add(name)


def export_sdf(
    model: RobotModel,
    masses: Mapping[UUID, MassProperties],
    visuals: Mapping[UUID, Sequence[MeshRef]] | None = None,
    collisions: Mapping[UUID, Sequence[MeshRef]] | None = None,
) -> SdfExport:
    """Write ``model`` as ``<model.name>.sdf``.

    Mesh URIs are written as given; Gazebo resolves relative ones against the SDF file.
    Raises :class:`SdfExportError` if validation finds errors, a link has no or invalid mass
    properties, a revolute or prismatic joint has no limits, or names clash.
    """
    report = validate(model)
    if not report.ok:
        problems = "; ".join(f"{i.code}: {i.message}" for i in report.errors)
        raise SdfExportError(f"model is not valid: {problems}")
    model, masses, visuals, collisions = to_joint_frames(
        model, masses, visuals or {}, collisions or {}
    )
    child_joint = {joint.child: joint for joint in model.joints}
    roots = [link for link in model.links if link.id not in child_joint]
    world_joints = [f"{link.name}_world_joint" for link in roots]
    _check_names(model, world_joints)

    sdf = etree.Element("sdf", version=SDF_VERSION)
    model_el = etree.SubElement(sdf, "model", name=model.name)
    for link, name in zip(roots, world_joints, strict=True):
        fixed = etree.SubElement(model_el, "joint", name=name, type="fixed")
        _text(fixed, "parent", _RESERVED)
        _text(fixed, "child", link.name)
    for link in model.links:
        model_el.append(
            _link(
                link,
                child_joint.get(link.id),
                masses.get(link.id),
                visuals.get(link.id, ()),
                collisions.get(link.id, ()),
            )
        )
    for joint in model.joints:
        model_el.append(_joint(model, joint))
    for c in model.loop_constraints:
        kind = "ball" if c.type is LoopConstraintType.CONNECT else "fixed"
        el = etree.SubElement(model_el, "joint", name=c.name, type=kind)
        link_a = model.link(c.link_a).name
        _pose(el, c.frame_a, relative_to=link_a)
        _text(el, "parent", link_a)
        _text(el, "child", model.link(c.link_b).name)

    data = etree.tostring(sdf, pretty_print=True, xml_declaration=True, encoding="UTF-8")
    return SdfExport({f"{model.name}.sdf": data})
