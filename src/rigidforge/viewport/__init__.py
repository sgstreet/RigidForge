"""3D viewport (pyvista/pyvistaqt over VTK). Only ``ui/`` and ``viewport/`` may import Qt or VTK.

``QT_API`` is forced to ``pyside6`` before pyvistaqt (through qtpy) can pick another binding.
"""

import os

os.environ["QT_API"] = "pyside6"
