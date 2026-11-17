"""Qt user interface (PySide6). Only ``ui/`` and ``viewport/`` may import Qt, pyvista or VTK.

``QT_API`` is forced to ``pyside6`` here, before anything imports qtpy or pyvistaqt, which
would otherwise pick another binding (design doc section 5). Never install a second binding.
"""

import os

os.environ["QT_API"] = "pyside6"
