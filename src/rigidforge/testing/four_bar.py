"""A four-bar linkage closed by a loop constraint (M3 task 8 test fixture).

A fixed base, a crank (0.1 m) and a rocker (0.2 m) hinged on it about y, and a coupler
(0.3 m) hinged on the crank's end. The coupler's far end and the rocker's top meet at
(0.4, 0, 0) with the joints at zero: a joint origin on each marks the point, and the loop
constraint is made from the two (``edits.add_loop_constraint``).
"""

from uuid import UUID

from rigidforge.core import edits
from rigidforge.core.geometry import Pose
from rigidforge.core.model import (
    Joint,
    JointLimits,
    JointOrigin,
    JointType,
    Link,
    LoopConstraintType,
    RobotModel,
)
from rigidforge.physics.inertia import MassProperties, solid_box

LIMITS = JointLimits(lower=-3.0, upper=3.0, effort=5.0, velocity=5.0)


def four_bar(kind: LoopConstraintType = LoopConstraintType.CONNECT) -> RobotModel:
    base, crank, coupler, rocker = (Link(name=n) for n in ("base", "crank", "coupler", "rocker"))
    coupler.joint_origins.append(JointOrigin(name="coupler_end", snapped=Pose(xyz=(0.3, 0, 0))))
    rocker.joint_origins.append(JointOrigin(name="rocker_top", snapped=Pose(xyz=(0, 0, 0.2))))

    def hinge(name: str, parent: Link, child: Link, at: tuple[float, float, float]) -> Joint:
        return Joint(
            name=name,
            type=JointType.REVOLUTE,
            parent=parent.id,
            child=child.id,
            origin=Pose(xyz=at),
            axis=(0.0, 1.0, 0.0),
            limits=LIMITS,
        )

    model = RobotModel(
        name="four_bar",
        links=[base, crank, coupler, rocker],
        joints=[
            hinge("crank_joint", base, crank, (0.0, 0.0, 0.0)),
            hinge("coupler_joint", crank, coupler, (0.1, 0.0, 0.0)),
            hinge("rocker_joint", base, rocker, (0.4, 0.0, -0.2)),
        ],
    )
    edits.add_loop_constraint(
        model, coupler.joint_origins[0].id, rocker.joint_origins[0].id, kind, "close"
    )
    return model


def four_bar_masses(model: RobotModel) -> dict[UUID, MassProperties]:
    """Small boxes along each bar."""
    sizes = {
        "base": (0.05, 0.05, 0.05),
        "crank": (0.1, 0.01, 0.01),
        "coupler": (0.3, 0.01, 0.01),
        "rocker": (0.01, 0.01, 0.2),
    }
    centres = {
        "base": (0.0, 0.0, 0.0),
        "crank": (0.05, 0.0, 0.0),
        "coupler": (0.15, 0.0, 0.0),
        "rocker": (0.0, 0.0, 0.1),
    }
    masses: dict[UUID, MassProperties] = {}
    for link in model.links:
        box = solid_box(0.1, sizes[link.name])
        masses[link.id] = box.transformed(((1, 0, 0), (0, 1, 0), (0, 0, 1)), centres[link.name])
    return masses
