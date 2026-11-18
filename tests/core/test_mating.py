"""Mate math (M2 task 7): where the child must move so its feature meets the parent's."""

import math

import numpy as np
import pytest

from rigidforge.core.mating import (
    MateFeature,
    face_to_face,
    joint_frame,
    mate_motion,
    rotation_between,
)


def _apply(m: np.ndarray, p: tuple[float, float, float]) -> np.ndarray:
    return m[:3, :3] @ np.asarray(p) + m[:3, 3]


def test_rotation_between_including_opposite_vectors() -> None:
    rng = np.random.default_rng(3)
    for _ in range(20):
        a, b = rng.normal(size=3), rng.normal(size=3)
        a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
        rot = rotation_between(a, b)
        assert np.allclose(rot @ a, b) and np.allclose(rot @ rot.T, np.eye(3))
    x = np.array([1.0, 0.0, 0.0])
    assert np.allclose(rotation_between(x, -x) @ x, -x)
    assert np.allclose(rotation_between(x, x), np.eye(3))


def test_face_to_face() -> None:
    parent = MateFeature((0.0, 0.0, 0.05), (0.0, 0.0, 1.0), on_plane=True)  # top face, up
    child = MateFeature((1.0, 2.0, 0.0), (0.0, 1.0, 0.0), on_plane=True)  # a side face
    assert face_to_face(parent, child)
    m = mate_motion(parent, child)
    assert np.allclose(_apply(m, child.origin), parent.origin)
    assert np.allclose(m[:3, :3] @ child.axis, (0.0, 0.0, -1.0))  # normals oppose
    gap = mate_motion(parent, child, offset=0.002)
    assert np.allclose(_apply(gap, child.origin), (0.0, 0.0, 0.052))
    flipped = mate_motion(parent, child, flip=True)
    assert np.allclose(flipped[:3, :3] @ child.axis, (0.0, 0.0, 1.0))


def test_coaxial_takes_the_smallest_turn_and_rotates_about_the_axis() -> None:
    parent = MateFeature((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), on_plane=False)  # a shaft
    child = MateFeature((0.3, 0.0, 0.0), (0.0, 0.0, -1.0), on_plane=False)  # bore, sign arbitrary
    m = mate_motion(parent, child)
    assert np.allclose(m[:3, :3], np.eye(3))  # already parallel: no turn, just a shift
    assert np.allclose(_apply(m, child.origin), parent.origin)
    turned = mate_motion(parent, child, angle=math.pi / 2)
    assert np.allclose(turned[:3, :3] @ np.array([1.0, 0.0, 0.0]), (0.0, 1.0, 0.0))
    assert np.allclose(_apply(turned, child.origin), parent.origin)  # the feature stays put


def test_motion_is_rigid_and_joint_frame_sits_on_the_parent() -> None:
    parent = MateFeature((0.1, 0.2, 0.3), (1.0, 1.0, 0.0), on_plane=False)
    child = MateFeature((-0.4, 0.0, 0.2), (0.0, 0.3, 0.9), on_plane=True)
    m = mate_motion(parent, child, angle=0.7, offset=-0.01)
    assert np.allclose(m[:3, :3] @ m[:3, :3].T, np.eye(3))
    assert np.linalg.det(m[:3, :3]) == pytest.approx(1.0)
    frame = joint_frame(parent)
    assert np.allclose(frame[:3, 3], parent.origin)
    assert np.allclose(frame[:3, 2], np.array(parent.axis) / math.sqrt(2))
    assert np.allclose(joint_frame(parent, reverse=True)[:3, 2], -frame[:3, 2])
