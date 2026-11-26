"""Mesh files for exports: binary STL and COLLADA, written from triangles in metres.

Pure functions of numpy arrays, deterministic (no timestamps, fixed number formatting), so
an export from a reloaded project gives the same bytes. MuJoCo reads STL (not COLLADA), so
MJCF always uses STL; URDF visuals may use COLLADA to carry the part colour.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from lxml import etree
from numpy.typing import NDArray

__all__ = [
    "MESH_SUFFIX",
    "DaeGeometry",
    "DaeNode",
    "MeshFormat",
    "dae_bytes",
    "dae_scene_bytes",
    "stl_bytes",
]

type MeshFormat = Literal["stl", "dae"]
MESH_SUFFIX: dict[MeshFormat, str] = {"stl": ".stl", "dae": ".dae"}

_COLLADA_NS = "http://www.collada.org/2005/11/COLLADASchema"
_EPOCH = "1970-01-01T00:00:00Z"
"""COLLADA 1.4.1 requires created/modified times; a fixed one keeps the bytes stable."""


def _corners_and_normals(
    vertices: NDArray[np.floating[Any]], triangles: NDArray[np.integer[Any]]
) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    t = np.asarray(triangles, np.int64).reshape(-1, 3)
    v = np.asarray(vertices, np.float64)
    corners = v[t]
    normals = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    lengths = np.linalg.norm(normals, axis=1, keepdims=True)
    normals = np.divide(normals, lengths, out=np.zeros_like(normals), where=lengths > 0)
    return t, normals


def stl_bytes(vertices: NDArray[np.floating[Any]], triangles: NDArray[np.integer[Any]]) -> bytes:
    """Binary STL (float32, facet normals from the winding, fixed header)."""
    t, normals = _corners_and_normals(vertices, triangles)
    record = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    data = np.zeros(len(t), record)
    data["n"] = normals
    data["v"] = np.asarray(vertices, np.float64)[t]
    header = b"RigidForge binary STL, metres".ljust(80, b" ")
    return header + np.uint32(len(t)).tobytes() + data.tobytes()


def _floats(values: NDArray[np.float64]) -> str:
    return " ".join(repr(float(x)) for x in values.ravel())


type Rgba = tuple[float, float, float, float]
DEFAULT_RGBA: Rgba = (0.7, 0.7, 0.7, 1.0)


@dataclass(frozen=True)
class DaeGeometry:
    """A triangle mesh stored once in a COLLADA file (metres)."""

    name: str
    vertices: NDArray[np.floating[Any]]
    triangles: NDArray[np.integer[Any]]


@dataclass(frozen=True)
class DaeNode:
    """A placed copy of one of the file's geometries."""

    name: str
    geometry: int
    """Index into the file's geometries."""
    matrix: NDArray[np.float64] = field(default_factory=lambda: np.eye(4))
    """4x4 transform from the geometry's frame to the file's frame."""
    rgba: Rgba | None = None
    """Colour (sRGB); grey when ``None``."""


def dae_bytes(
    vertices: NDArray[np.floating[Any]],
    triangles: NDArray[np.integer[Any]],
    name: str,
    rgba: Rgba | None = None,
) -> bytes:
    """COLLADA 1.4.1 holding one mesh with one Phong material (``rgba``, grey when
    ``None``), in metres with Z up."""
    return dae_scene_bytes([DaeGeometry(name, vertices, triangles)], [DaeNode(name, 0, rgba=rgba)])


def dae_scene_bytes(geometries: Sequence[DaeGeometry], nodes: Sequence[DaeNode]) -> bytes:
    """COLLADA 1.4.1 scene: each geometry stored once (per-facet normals), placed by one
    node per copy with its own transform and Phong material, in metres with Z up.

    Used for a whole link in one file: the link's parts as nodes, copies of one part
    sharing a geometry. One material per distinct colour, in order of first use.
    """
    ns = _COLLADA_NS
    E = etree.Element
    S = etree.SubElement

    def tag(name: str) -> str:
        return f"{{{ns}}}{name}"

    root = E(tag("COLLADA"), nsmap={None: ns}, version="1.4.1")
    asset = S(root, tag("asset"))
    S(S(asset, tag("contributor")), tag("authoring_tool")).text = "RigidForge"
    S(asset, tag("created")).text = _EPOCH
    S(asset, tag("modified")).text = _EPOCH
    S(asset, tag("unit"), name="meter", meter="1")
    S(asset, tag("up_axis")).text = "Z_UP"

    colours: dict[Rgba, int] = {}
    for node in nodes:
        colours.setdefault(node.rgba or DEFAULT_RGBA, len(colours))
    effects = S(root, tag("library_effects"))
    materials = S(root, tag("library_materials"))
    for colour, index in colours.items():
        effect = S(effects, tag("effect"), id=f"effect{index}")
        technique = S(S(effect, tag("profile_COMMON")), tag("technique"), sid="common")
        phong = S(technique, tag("phong"))
        S(S(phong, tag("diffuse")), tag("color")).text = _floats(np.array(colour))
        if colour[3] < 1.0:
            S(S(phong, tag("transparency")), tag("float")).text = repr(float(colour[3]))
        material = S(materials, tag("material"), id=f"material{index}", name=f"material{index}")
        S(material, tag("instance_effect"), url=f"#effect{index}")

    library = S(root, tag("library_geometries"))
    for g, geometry in enumerate(geometries):
        t, normals = _corners_and_normals(geometry.vertices, geometry.triangles)
        v = np.asarray(geometry.vertices, np.float64)
        mesh = S(S(library, tag("geometry"), id=f"mesh{g}", name=geometry.name), tag("mesh"))
        for kind, values in (("positions", v), ("normals", normals)):
            source_id = f"mesh{g}-{kind}"
            source = S(mesh, tag("source"), id=source_id)
            array = S(source, tag("float_array"), id=f"{source_id}-array", count=str(values.size))
            array.text = _floats(values)
            accessor = S(
                S(source, tag("technique_common")),
                tag("accessor"),
                source=f"#{source_id}-array",
                count=str(len(values)),
                stride="3",
            )
            for axis in "XYZ":
                S(accessor, tag("param"), name=axis, type="float")
        vertices_el = S(mesh, tag("vertices"), id=f"mesh{g}-vertices")
        S(vertices_el, tag("input"), semantic="POSITION", source=f"#mesh{g}-positions")
        tris = S(mesh, tag("triangles"), material="material", count=str(len(t)))
        S(tris, tag("input"), semantic="VERTEX", source=f"#mesh{g}-vertices", offset="0")
        S(tris, tag("input"), semantic="NORMAL", source=f"#mesh{g}-normals", offset="1")
        facet = np.repeat(np.arange(len(t), dtype=np.int64), 3).reshape(-1, 3)
        S(tris, tag("p")).text = " ".join(map(str, np.stack([t, facet], axis=2).ravel()))

    scenes = S(root, tag("library_visual_scenes"))
    scene = S(scenes, tag("visual_scene"), id="scene")
    for n, node in enumerate(nodes):
        el = S(scene, tag("node"), id=f"node{n}", name=node.name)
        matrix = np.asarray(node.matrix, np.float64)
        if not np.array_equal(matrix, np.eye(4)):
            S(el, tag("matrix")).text = _floats(matrix)  # row-major, column vectors
        instance = S(el, tag("instance_geometry"), url=f"#mesh{node.geometry}")
        bind = S(S(instance, tag("bind_material")), tag("technique_common"))
        index = colours[node.rgba or DEFAULT_RGBA]
        S(bind, tag("instance_material"), symbol="material", target=f"#material{index}")
    S(S(root, tag("scene")), tag("instance_visual_scene"), url="#scene")
    return etree.tostring(root, pretty_print=True, xml_declaration=True, encoding="UTF-8")
