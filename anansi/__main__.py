"""Allow ``python -m anansi`` to start the programme.

Purpose
    Provide the conventional module entry point so no installation step
    is needed: unpack the folder anywhere and run ``python -m anansi``
    from inside it.
"""

import sys

from .cli import main

sys.exit (main ())
