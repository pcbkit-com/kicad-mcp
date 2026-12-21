"""Refuse to start without a trusted directory selected by the user."""

import sys
from pathlib import Path

from pcbkit_kicad.cli import main

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--root":
        sys.exit("Select a KiCad project directory in the extension settings.")
    root = Path(sys.argv[2])
    if not root.is_absolute() or not root.is_dir():
        sys.exit("The selected KiCad project directory must be an absolute path to an existing folder.")
    sys.exit(main())
