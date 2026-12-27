"""Command-line interface and programme entry point.

Purpose
    Parse arguments, open the store, take control of the terminal, and
    run the interactive application, translating failures into GNU-style
    diagnostics and exit statuses.

Design
    Follows the GNU Coding Standards for command-line programmes:
    ``--help`` and ``--version`` print to standard output and exit 0;
    diagnostics take the form ``anansi: message`` on standard error;
    exit status 0 means success, 1 a runtime failure, 2 a usage error
    (argparse's own convention for bad arguments).

Sources
    * GNU Coding Standards, sec. 4.7 "Standards for Command Line
      Interfaces" (--help, --version) and sec. 4.4 "Formatting Error
      Messages".
"""

import argparse
import os
import sqlite3
import sys

from . import PROGRAM_NAME, __version__
from . import engine, store, ui
from .terminal import Terminal

VERSION_TEXT = """%s (Griswold & Hamilton) %s
Written for Griswold & Hamilton as GH-ANANSI-001.""" % (
  PROGRAM_NAME, __version__)


def build_parser ():
  """Return the argparse parser describing Anansi's options."""
  p = argparse.ArgumentParser (
    prog=PROGRAM_NAME,
    description="Touch-typing trainer for the terminal.",
    epilog="Statistics are kept in a local SQLite file; see --db.")
  p.add_argument ("--db", metavar="PATH",
                  help="statistics database (default: %s)"
                  % store.default_db_path ())
  p.add_argument ("--free", action="store_true",
                  help="start in free mode (errors stand) instead of"
                  " strict mode")
  p.add_argument ("--no-colour", "--no-color", dest="colour",
                  action="store_false",
                  help="disable ANSI colour")
  # Handled by hand rather than with argparse's "version" action,
  # because that action re-wraps the text and spoils the GNU layout.
  p.add_argument ("--version", action="store_true",
                  help="show version information and exit")
  return p


def error (message):
  """Print MESSAGE to stderr in GNU form ("anansi: message")."""
  sys.stderr.write ("%s: %s\n" % (PROGRAM_NAME, message))


def main (argv=None):
  """Run the programme; return its exit status."""
  args = build_parser ().parse_args (argv)
  if args.version:
    sys.stdout.write (VERSION_TEXT + "\n")
    return 0
  if not sys.stdin.isatty ():
    error ("standard input is not a terminal; run anansi interactively")
    return 1
  path = args.db or store.default_db_path ()
  try:
    db = store.Store (path)
  except (OSError, sqlite3.Error) as exc:
    error ("cannot open database %s: %s" % (path, exc))
    return 1
  mode = engine.FREE if args.free else engine.STRICT
  # NO_COLOR is an informal cross-tool convention (no-color.org):
  # its presence, whatever its value, requests uncoloured output.
  colour = args.colour and "NO_COLOR" not in os.environ
  try:
    with Terminal (colour=colour) as term:
      ui.App (term, db, mode=mode).run ()
  except KeyboardInterrupt:
    # On Windows, Ctrl-C may still arrive as a signal rather than as a
    # keystroke; treat it as a quiet request to quit.  Sessions already
    # completed were saved as they ended, so nothing is lost.
    pass
  finally:
    db.close ()
  return 0


if __name__ == "__main__":
  sys.exit (main ())
