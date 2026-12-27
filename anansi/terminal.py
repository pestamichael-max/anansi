"""Platform shim for raw keyboard input and ANSI screen output.

Purpose
    Present one small, uniform interface for reading single keystrokes
    without echo and for painting the screen, so that every other
    module may remain ignorant of the operating system beneath it.

Design
    Two back ends sit behind the ``Terminal`` class:

    * Windows: keystrokes are read with ``msvcrt.getwch`` (which returns
      a Unicode character without waiting for Enter), and the console is
      switched into "virtual terminal" mode through ``SetConsoleMode`` so
      that ANSI escape sequences are honoured, as they are on Linux.
    * POSIX (Linux, macOS): standard input is placed in cbreak mode with
      ``tty.setcbreak`` (keys arrive one at a time, unechoed, while
      Ctrl-C is delivered to us as a byte rather than killing us because
      we also clear ISIG), and ``select`` provides read timeouts.

    Keys are normalised into a small vocabulary: printable characters
    are returned as themselves; the special keys become the constants
    ``KEY_BACKSPACE``, ``KEY_ENTER``, ``KEY_ESCAPE``, ``KEY_INTERRUPT``
    and ``KEY_OTHER``.

Sources
    * Python documentation, ``msvcrt`` -- getwch/kbhit semantics, and
      the convention that function and arrow keys arrive as a prefix
      character (``'\\x00'`` or ``'\\xe0'``) followed by a scan code.
    * Python documentation, ``termios``, ``tty`` and ``select``.
    * Microsoft documentation, "Console Virtual Terminal Sequences":
      ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004 on the output handle.
    * ECMA-48 (ANSI X3.64) control sequences: CSI ``ESC [`` forms for
      cursor positioning, erasure and SGR colour.
"""

import os
import sys
import time

#: True when running under Windows, where the msvcrt back end applies.
IS_WINDOWS = os.name == "nt"

# Normalised special keys.  Printable keys are returned verbatim, so
# these sentinels are deliberately multi-character strings that no
# single keystroke can ever equal.
KEY_BACKSPACE = "<BACKSPACE>"
KEY_ENTER = "<ENTER>"
KEY_ESCAPE = "<ESCAPE>"
KEY_INTERRUPT = "<INTERRUPT>"
KEY_OTHER = "<OTHER>"

# ECMA-48 control sequences used by the renderer.
CSI = "\x1b["
CLEAR_SCREEN = CSI + "2J" + CSI + "H"
CLEAR_TO_EOL = CSI + "K"
HIDE_CURSOR = CSI + "?25l"
SHOW_CURSOR = CSI + "?25h"
RESET = CSI + "0m"


def move_to (row, col):
  """Return the CSI sequence placing the cursor at ROW, COL (1-based)."""
  return "%s%d;%dH" % (CSI, row, col)


def normalise_key (ch):
  """Map a raw character from either back end onto the key vocabulary.

  CH is a one-character string.  Returns that character if it is
  printable, else one of the ``KEY_*`` sentinels.
  """
  if ch in ("\x7f", "\x08"):
    # POSIX terminals send DEL (0x7f) for Backspace; the Windows
    # console sends BS (0x08).  Both mean "erase one".
    return KEY_BACKSPACE
  if ch in ("\r", "\n"):
    return KEY_ENTER
  if ch == "\x1b":
    return KEY_ESCAPE
  if ch == "\x03":
    return KEY_INTERRUPT
  if ch.isprintable ():
    return ch
  return KEY_OTHER


class Terminal:
  """Context manager owning the terminal for the life of the programme.

  On entry the terminal is put into raw-ish key mode and the cursor is
  hidden; on exit every alteration is reversed, even after an error.
  Use ``read_key`` for input and ``write`` / ``flush`` for output.
  """

  def __init__ (self, colour=True):
    """Prepare (but do not yet enter) terminal control.

    COLOUR, if false, makes ``style`` return text unadorned, for
    terminals or tastes that reject ANSI colour.
    """
    self.colour = colour
    self._saved_attrs = None
    self._saved_console_mode = None
    self._fd = None
    #: Bytes read from the terminal but not yet returned as keys.
    self._pending = b""

  # -- lifecycle --------------------------------------------------------

  def __enter__ (self):
    """Enter key mode, enable ANSI handling, and hide the cursor."""
    if IS_WINDOWS:
      self._enable_windows_vt ()
      # The legacy console may default to a code page that cannot
      # represent the block glyphs used in the history chart.
      try:
        sys.stdout.reconfigure (encoding="utf-8")
      except (AttributeError, ValueError):
        pass
    else:
      import termios
      import tty
      self._fd = sys.stdin.fileno ()
      self._saved_attrs = termios.tcgetattr (self._fd)
      tty.setcbreak (self._fd)
      # cbreak leaves ISIG set, so Ctrl-C would raise KeyboardInterrupt
      # mid-drill.  Clearing ISIG delivers it to us as '\x03' instead,
      # which we translate into an orderly retreat to the menu.
      attrs = termios.tcgetattr (self._fd)
      attrs[3] &= ~termios.ISIG
      termios.tcsetattr (self._fd, termios.TCSANOW, attrs)
    self.write (HIDE_CURSOR)
    self.flush ()
    return self

  def __exit__ (self, exc_type, exc, tb):
    """Restore every terminal setting altered by ``__enter__``."""
    self.write (RESET + SHOW_CURSOR + "\n")
    self.flush ()
    if IS_WINDOWS:
      self._restore_windows_mode ()
    elif self._saved_attrs is not None:
      import termios
      termios.tcsetattr (self._fd, termios.TCSADRAIN, self._saved_attrs)
    return False

  def _enable_windows_vt (self):
    """Switch the Windows console output into VT (ANSI) mode.

    Failure is tolerated silently: Windows Terminal already speaks
    ANSI, and on very old consoles the user may pass --no-colour.
    """
    try:
      import ctypes
      kernel32 = ctypes.windll.kernel32
      handle = kernel32.GetStdHandle (-11)  # STD_OUTPUT_HANDLE
      mode = ctypes.c_uint32 ()
      if kernel32.GetConsoleMode (handle, ctypes.byref (mode)):
        self._saved_console_mode = mode.value
        # 0x0004 = ENABLE_VIRTUAL_TERMINAL_PROCESSING
        kernel32.SetConsoleMode (handle, mode.value | 0x0004)
    except (AttributeError, OSError):
      pass

  def _restore_windows_mode (self):
    """Return the Windows console to the mode found on entry."""
    if self._saved_console_mode is None:
      return
    try:
      import ctypes
      kernel32 = ctypes.windll.kernel32
      handle = kernel32.GetStdHandle (-11)
      kernel32.SetConsoleMode (handle, self._saved_console_mode)
    except (AttributeError, OSError):
      pass

  # -- input ------------------------------------------------------------

  def read_key (self, timeout=None):
    """Return the next normalised key, or None if TIMEOUT elapses first.

    TIMEOUT is in seconds; None waits indefinitely.
    """
    if IS_WINDOWS:
      return self._read_key_windows (timeout)
    return self._read_key_posix (timeout)

  def _read_key_windows (self, timeout):
    """msvcrt back end; polls ``kbhit`` because getwch cannot time out."""
    import msvcrt
    deadline = None if timeout is None else time.monotonic () + timeout
    while not msvcrt.kbhit ():
      if deadline is not None and time.monotonic () >= deadline:
        return None
      time.sleep (0.01)
    ch = msvcrt.getwch ()
    if ch in ("\x00", "\xe0"):
      # Function and arrow keys arrive as a prefix plus a scan code;
      # consume the scan code so it is not mistaken for a letter.
      msvcrt.getwch ()
      return KEY_OTHER
    return normalise_key (ch)

  def _read_key_posix (self, timeout):
    """termios back end; ``select`` supplies the timeout.

    One read may deliver several keys; those not yet returned wait in
    ``_pending`` for the next call, so that none is lost.
    """
    if not self._pending and not self._fill (timeout):
      return None
    if not self._pending:
      return KEY_INTERRUPT  # End of input: treat as a request to stop.
    if self._pending[0] == 0x1b and len (self._pending) > 1:
      # An escape *sequence* (arrow, function key), not a lone Esc.
      self._take (self._escape_length ())
      return KEY_OTHER
    # The first byte of a UTF-8 character declares its length.
    first = self._pending[0]
    length = 1 + (first >= 0xc0) + (first >= 0xe0) + (first >= 0xf0)
    while len (self._pending) < length:
      had = len (self._pending)
      if not self._fill (0.05) or len (self._pending) == had:
        break
    try:
      return normalise_key (self._pending[:length].decode ("utf-8"))
    except UnicodeDecodeError:
      length = 1  # Discard one byte and resume with the next.
      return KEY_OTHER
    finally:
      self._take (length)

  def _fill (self, timeout):
    """Append waiting input to ``_pending``; return False on timeout."""
    import select
    ready, _, _ = select.select ([self._fd], [], [], timeout)
    if not ready:
      return False
    self._pending += os.read (self._fd, 1024)
    return True

  def _take (self, count):
    """Discard the first COUNT bytes of ``_pending``."""
    self._pending = self._pending[count:]

  def _escape_length (self):
    """Return the length of the escape sequence opening ``_pending``."""
    data = self._pending
    if data[1:2] == b"O":
      return 3  # SS3: ESC O and one letter.
    if data[1:2] != b"[":
      return 2  # Alt with a key: ESC and that key.
    # CSI: parameters, then one final byte from 0x40 to 0x7e.
    for i in range (2, len (data)):
      if 0x40 <= data[i] <= 0x7e:
        return i + 1
    return len (data)

  # -- output -----------------------------------------------------------

  def write (self, text):
    """Queue TEXT for output; nothing appears until ``flush``."""
    sys.stdout.write (text)

  def flush (self):
    """Deliver queued output to the screen."""
    sys.stdout.flush ()

  def size (self):
    """Return (columns, rows), falling back to 80 x 24."""
    import shutil
    cols, rows = shutil.get_terminal_size ((80, 24))
    return cols, rows

  def style (self, text, *codes):
    """Wrap TEXT in SGR CODES (e.g. "32" for green) when colour is on."""
    if not self.colour or not codes:
      return text
    return "%s%sm%s%s" % (CSI, ";".join (codes), text, RESET)
