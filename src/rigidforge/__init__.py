"""RigidForge: build robot models from CAD and meshes, export URDF, MJCF, SDF and USD."""

import os
from pathlib import Path

__version__ = "0.6.1"


def _point_usd_at_its_plugins() -> None:
    """Inside an AppImage, tell USD where its ``plugInfo.json`` files are (M4 task 1 spike).

    linuxdeploy moves usd-core's shared library into the AppImage's ``usr/lib``, and USD
    looks for its plugin files beside that library, so it aborts on the first ``pxr`` import
    ("Failed to find the plugInfo.json file that declares the plugin for ArDefaultResolver").
    The files stay in the ``pxr`` package (``pxr/pluginfo``). This runs when ``rigidforge``
    is imported, before any ``pxr`` import, in the GUI and in its worker processes; outside
    an AppImage (no ``APPDIR``) it does nothing, and a ``PXR_PLUGINPATH_NAME`` the user set
    is kept.
    """
    if "APPDIR" not in os.environ or "PXR_PLUGINPATH_NAME" in os.environ:
        return
    import importlib.util

    spec = importlib.util.find_spec("pxr")
    if spec is None or spec.origin is None:
        return
    pluginfo = Path(spec.origin).parent / "pluginfo"
    if pluginfo.is_dir():
        os.environ["PXR_PLUGINPATH_NAME"] = str(pluginfo)


_point_usd_at_its_plugins()
