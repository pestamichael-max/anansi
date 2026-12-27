"""Anansi (GH-ANANSI-001): a touch-typing trainer for the terminal.

Purpose
    Anansi cultivates touch-typing fluency through graduated drills,
    measured with conventional words-per-minute and accuracy metrics,
    and it remembers per-key and per-bigram weaknesses so that later
    drills may dwell upon them.

Design
    The package is written against the Python standard library alone,
    so that one and the same source tree runs unaltered upon Windows
    and upon Linux.  It is divided into these strata:

        terminal  -- platform shim: raw key input and ANSI output
        lessons   -- the curriculum and the generation of drill text
        engine    -- a pure, clock-injected model of one drill session
        store     -- SQLite persistence with an ISO 8601 schema log
        ui        -- menus and live rendering upon the terminal
        cli       -- argument parsing and the program's entry point

    Each installation is wholly self-contained; it neither knows nor
    inquires whether any sibling installation exists elsewhere.

Sources
    The name follows the Griswold & Hamilton alternation of aviary and
    mythological names: Anansi, the spider of Akan tradition, whose
    many legs answer well enough to ten busy fingers.
"""

#: Semantic version of the package, reported by ``anansi --version``.
__version__ = "0.1.0"

#: Programme name used in diagnostics, per GNU convention
#: ("program: message").
PROGRAM_NAME = "anansi"
