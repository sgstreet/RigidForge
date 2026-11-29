"""``python -m rigidforge``: the GUI (the entry point Briefcase packages call, M4 task 2).

The guard matters: worker processes are spawned and re-import ``__main__``.
"""

import sys

if __name__ == "__main__":
    from rigidforge.ui.app import main

    sys.exit(main())
