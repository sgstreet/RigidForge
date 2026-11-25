"""Mesh files for exports: binary STL and COLLADA, written from triangles in metres.

Pure functions of numpy arrays, deterministic (no timestamps, fixed number formatting), so
an export from a reloaded project gives the same bytes. MuJoCo reads STL (not COLLADA), so
MJCF always uses STL; URDF visuals may use COLLADA to carry the part colour.
"""

from typing import Any, Literal

import numpy as np
from lxml import etree
from numpy.typing import NDArray

__all__ = ["MESH_SUFFIX", "MeshFormat", "dae_bytes", "stl_bytes"]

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


def dae_bytes(
    vertices: NDArray[np.floating[Any]],
    triangles: NDArray[np.integer[Any]],
    name: str,
    rgba: tuple[float, float, float, float] | None = None,
) -> bytes:
    """COLLADA 1.4.1: one mesh with per-facet normals and one Phong material (``rgba``,
    grey when ``None``), in metres with Z up."""
    t, normals = _corners_and_normals(vertices, triangles)
    v = np.asarray(vertices, np.float64)
    ns = _COLLADA_NS
    E = etree.Element
    S = etree.SubElement

    root = E(f"{{{ns}}}COLLADA", nsmap={None: ns}, version="1.4.1")
    asset = S(root, f"{{{ns}}}asset")
    contributor = S(asset, f"{{{ns}}}contributor")
    S(contributor, f"{{{ns}}}authoring_tool").text = "RigidForge"
    S(asset, f"{{{ns}}}created").text = _EPOCH
    S(asset, f"{{{ns}}}modified").text = _EPOCH
    S(asset, f"{{{ns}}}unit", name="meter", meter="1")
    S(asset, f"{{{ns}}}up_axis").text = "Z_UP"

    colour = rgba or (0.7, 0.7, 0.7, 1.0)
    effects = S(root, f"{{{ns}}}library_effects")
    effect = S(effects, f"{{{ns}}}effect", id="effect")
    technique = S(S(effect, f"{{{ns}}}profile_COMMON"), f"{{{ns}}}technique", sid="common")
    phong = S(technique, f"{{{ns}}}phong")
    S(S(phong, f"{{{ns}}}diffuse"), f"{{{ns}}}color").text = _floats(np.array(colour))
    if colour[3] < 1.0:
        S(S(phong, f"{{{ns}}}transparency"), f"{{{ns}}}float").text = repr(float(colour[3]))
    materials = S(root, f"{{{ns}}}library_materials")
    material = S(materials, f"{{{ns}}}material", id="material", name="material")
    S(material, f"{{{ns}}}instance_effect", url="#effect")

    geometries = S(root, f"{{{ns}}}library_geometries")
    geometry = S(geometries, f"{{{ns}}}geometry", id="mesh", name=name)
    mesh = S(geometry, f"{{{ns}}}mesh")
    for source_id, values in (("positions", v), ("normals", normals)):
        source = S(mesh, f"{{{ns}}}source", id=source_id)
        array = S(source, f"{{{ns}}}float_array", id=f"{source_id}-array", count=str(values.size))
        array.text = _floats(values)
        accessor = S(
            S(source, f"{{{ns}}}technique_common"),
            f"{{{ns}}}accessor",
            source=f"#{source_id}-array",
            count=str(len(values)),
            stride="3",
        )
        for axis in "XYZ":
            S(accessor, f"{{{ns}}}param", name=axis, type="float")
    vertices_el = S(mesh, f"{{{ns}}}vertices", id="vertices")
    S(vertices_el, f"{{{ns}}}input", semantic="POSITION", source="#positions")
    tris = S(mesh, f"{{{ns}}}triangles", material="material", count=str(len(t)))
    S(tris, f"{{{ns}}}input", semantic="VERTEX", source="#vertices", offset="0")
    S(tris, f"{{{ns}}}input", semantic="NORMAL", source="#normals", offset="1")
    facet = np.repeat(np.arange(len(t), dtype=np.int64), 3).reshape(-1, 3)
    S(tris, f"{{{ns}}}p").text = " ".join(map(str, np.stack([t, facet], axis=2).ravel()))

    scenes = S(root, f"{{{ns}}}library_visual_scenes")
    scene = S(scenes, f"{{{ns}}}visual_scene", id="scene")
    node = S(scene, f"{{{ns}}}node", id="node", name=name)
    instance = S(node, f"{{{ns}}}instance_geometry", url="#mesh")
    bind = S(S(instance, f"{{{ns}}}bind_material"), f"{{{ns}}}technique_common")
    S(bind, f"{{{ns}}}instance_material", symbol="material", target="#material")
    S(S(root, f"{{{ns}}}scene"), f"{{{ns}}}instance_visual_scene", url="#scene")
    return etree.tostring(root, pretty_print=True, xml_declaration=True, encoding="UTF-8")
