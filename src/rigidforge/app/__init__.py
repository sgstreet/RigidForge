"""The headless application layer, shared by every front end (M2 task 27).

``core/``, ``importers/``, ``physics/`` and ``exporters/`` hold the model and the maths. This
package holds what runs the app on top of them: the open project document with undo
(``document``, ``undo``), selection and visibility, joint making by picking (``mating``),
the edit commands behind the menus (``commands``), the values the property panel shows
(``mass_view``), opening and saving with recovery (``files``), the worker process pool
(``workers``), and the user's settings (``settings``).

Like the core it never imports Qt, pyvista or VTK (ruff's banned-api rule and
``tests/test_layering.py`` check this), so the Qt GUI (``ui/``) is one front end
over it and another, such as a web UI, can reuse it. Notification is plain callbacks
(``events.Event``); the Qt layer turns them into signals.
"""
