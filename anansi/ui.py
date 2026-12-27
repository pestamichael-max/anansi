"""Menus, live drill rendering, and the history view.

Purpose
    Conduct the interactive programme: present the menu, run a drill
    with continuous visual feedback, report its result, persist it, and
    display the typist's history and weak points.

Design
    Rendering is split into pure helpers (``wrap_spans``, ``render_text``,
    ``sparkline``) that turn state into strings, and the impure
    ``App`` class that reads keys and writes those strings through a
    ``terminal.Terminal``.  The pure helpers are unit-tested; the App is
    exercised by hand.

    The drill screen repaints in place (cursor home, overwrite, erase to
    end of line) rather than clearing, which avoids flicker on slower
    consoles.  It also repaints on a short read timeout so that the
    clock and live speed keep moving while the typist pauses.

    Colour key for the target text:
        green           correctly typed
        red background  wrong character standing (FREE mode), or the
                        key just missed (STRICT mode)
        reverse video   the cursor: the next character to type
        dim             not yet reached

Sources
    ECMA-48 SGR parameters: 2 dim, 7 reverse, 32 green, 33 yellow,
    36 cyan, 41 red background, 1 bold.
"""

import time

from . import PROGRAM_NAME, __version__
from . import engine, lessons
from .terminal import (CLEAR_SCREEN, CLEAR_TO_EOL, KEY_BACKSPACE,
                       KEY_ENTER, KEY_ESCAPE, KEY_INTERRUPT, move_to)

#: Width at which drill text wraps, at most; narrower terminals win.
MAX_TEXT_WIDTH = 72

#: Length of the timed baseline test, in seconds.
BASELINE_SECONDS = 60

#: Eight-step block glyphs for the speed sparkline (low to high).
SPARK_GLYPHS = "▁▂▃▄▅▆▇█"


# -- pure helpers -------------------------------------------------------

def wrap_spans (text, width):
  """Split TEXT into line spans (start, end) no wider than WIDTH.

  Breaks fall after spaces so that each space stays attached to the
  word before it; indices therefore map one-to-one onto TEXT, which the
  renderer needs in order to colour each character by its position.
  A word longer than WIDTH is broken hard.
  """
  spans = []
  start = 0
  n = len (text)
  while start < n:
    end = min (start + width, n)
    if end < n:
      # Retreat to just after the last space within the window.
      brk = text.rfind (" ", start, end)
      if brk >= start:
        end = brk + 1
    spans.append ((start, end))
    start = end
  return spans


def char_state (session, i, missed):
  """Classify target index I of SESSION for colouring.

  Returns one of "done", "wrong", "cursor", "missed", "todo".  MISSED is
  true when the most recent keystroke was an error (used in STRICT mode
  to flash the cursor red).
  """
  pos = session.position
  if i < pos:
    return "done" if session.typed[i] == session.target[i] else "wrong"
  if i == pos:
    return "missed" if missed else "cursor"
  return "todo"


def render_text (session, width, style, missed=False):
  """Return the target text of SESSION as styled lines of WIDTH.

  STYLE is a callable like ``Terminal.style``.  Spaces in wrong or
  cursor positions are shown as a visible middle dot so the typist can
  see an expected or mistaken space.
  """
  codes = {"done": ("32",), "wrong": ("41",), "cursor": ("7",),
           "missed": ("41", "1"), "todo": ("2",)}
  lines = []
  for start, end in wrap_spans (session.target, width):
    parts = []
    for i in range (start, end):
      state = char_state (session, i, missed)
      ch = session.target[i]
      if ch == " " and state in ("wrong", "cursor", "missed"):
        ch = "·"
      parts.append (style (ch, *codes[state]))
    lines.append ("".join (parts))
  return lines


def sparkline (values):
  """Return a one-line block chart of VALUES scaled to their range."""
  if not values:
    return ""
  lo, hi = min (values), max (values)
  if hi - lo < 1e-9:
    return SPARK_GLYPHS[3] * len (values)
  steps = len (SPARK_GLYPHS) - 1
  return "".join (SPARK_GLYPHS[int (round ((v - lo) / (hi - lo) * steps))]
                  for v in values)


def format_stats (stats):
  """Return a compact one-line summary of an engine stats dict."""
  return ("%5.1f wpm net  %5.1f gross  %5.1f%% accuracy  %4.0fs"
          % (stats["wpm_net"], stats["wpm_gross"],
             stats["accuracy"] * 100, stats["seconds"]))


# -- the application ----------------------------------------------------

class App:
  """The interactive programme, bound to one terminal and one store."""

  def __init__ (self, term, store, mode=engine.STRICT, rng=None):
    """Bind TERM (an entered Terminal) and STORE; begin in MODE."""
    self.term = term
    self.store = store
    self.mode = mode
    self.rng = rng or lessons.default_rng ()

  # -- small conveniences ----------------------------------------------

  def _screen (self, lines):
    """Clear the screen and print LINES, one per row."""
    self.term.write (CLEAR_SCREEN + "\n".join (lines) + "\n")
    self.term.flush ()

  def _wait_key (self):
    """Block for one key and return it."""
    return self.term.read_key ()

  def _text_width (self):
    """Return the drill wrap width for the current terminal size."""
    cols, _ = self.term.size ()
    return max (20, min (MAX_TEXT_WIDTH, cols - 4))

  # -- main menu --------------------------------------------------------

  def run (self):
    """Show the main menu until the typist quits."""
    actions = {
      "1": self.menu_curriculum,
      "2": lambda: self.drill ("Common words",
                               lessons.common_words_text (self.rng)),
      "3": lambda: self.drill ("Prose passage",
                               lessons.passage_text (self.rng)),
      "4": self.adaptive,
      "5": self.baseline,
      "6": self.history,
      "7": self.toggle_mode,
    }
    while True:
      s = self.term.style
      self._screen ([
        s ("%s %s" % (PROGRAM_NAME.capitalize (), __version__), "1", "36")
        + "  -- touch-typing trainer",
        "",
        "  1  Lessons (key-by-key curriculum)",
        "  2  Common words",
        "  3  Prose passage",
        "  4  Your weak spots (adaptive)",
        "  5  Baseline test (%d seconds)" % BASELINE_SECONDS,
        "  6  History and progress",
        "  7  Mode: %s  (press to toggle)" % s (self.mode.upper (), "33"),
        "",
        "  q  Quit",
        "",
        s ("Strict mode makes you fix each miss before moving on;"
           " free mode lets errors stand.", "2"),
      ])
      key = self._wait_key ()
      if key in ("q", "Q", KEY_ESCAPE, KEY_INTERRUPT):
        return
      action = actions.get (key)
      if action:
        action ()

  def toggle_mode (self):
    """Flip between STRICT and FREE modes."""
    self.mode = engine.FREE if self.mode == engine.STRICT else engine.STRICT

  def menu_curriculum (self):
    """Let the typist pick a curriculum stage, then run its drill."""
    s = self.term.style
    lines = [s ("Lessons", "1", "36"), ""]
    for i, (title, new) in enumerate (lessons.STAGES):
      label = "abcdefghijklmn"[i]
      shown = new if len (new) <= 8 else new[:8] + "..."
      lines.append ("  %s  %-18s new keys: %s" % (label, title, shown))
    lines += ["", "  Esc  back", "",
              s ("Stay on a stage until you pass 95% accuracy without"
                 " looking at the keys.", "2")]
    self._screen (lines)
    key = self._wait_key ()
    if key and len (key) == 1 and key in "abcdefghijklmn":
      index = "abcdefghijklmn".index (key)
      title = lessons.STAGES[index][0]
      self.drill ("Lesson: %s" % title,
                  lessons.stage_text (index, self.rng))

  def adaptive (self):
    """Drill the typist's worst recent bigrams."""
    weak = self.store.weakest_bigrams ()
    if not weak:
      self._screen (["Not enough history yet to find weak spots.",
                     "Do a few drills first, then come back.",
                     "", "Press any key."])
      self._wait_key ()
      return
    self.drill ("Weak spots: %s" % " ".join (repr (b) for b in weak),
                lessons.adaptive_text (weak, self.rng))

  def baseline (self):
    """Run the timed baseline test on common words."""
    text = lessons.common_words_text (self.rng, count=200)
    self.drill ("Baseline test", text, limit=BASELINE_SECONDS)

  # -- the drill --------------------------------------------------------

  def drill (self, lesson, text, limit=None):
    """Run one drill over TEXT; LIMIT, if given, is a time cap in seconds.

    Esc or Ctrl-C abandons the drill.  Timed drills are saved however
    they end; untimed drills are saved only if completed, since a
    fragment would distort the averages.
    """
    session = engine.Session (text, self.mode)
    missed = False
    aborted = False
    self.term.write (CLEAR_SCREEN)
    while True:
      now = time.monotonic ()
      if limit is not None and session.elapsed (now) >= limit:
        session.stop (now)
        break
      self._paint_drill (lesson, session, now, limit, missed)
      if session.finished:
        break
      key = self.term.read_key (timeout=0.25)
      if key is None:
        continue
      if key in (KEY_ESCAPE, KEY_INTERRUPT):
        session.stop (time.monotonic ())
        aborted = True
        break
      if key == KEY_BACKSPACE:
        session.backspace ()
        missed = False
      elif len (key) == 1:
        missed = not session.type_char (key, time.monotonic ())
    saved = None
    if limit is not None or not aborted:
      saved = self.store.save_session (lesson, session)
    self._result (lesson, session, saved is not None)

  def _paint_drill (self, lesson, session, now, limit, missed):
    """Repaint the drill screen in place."""
    s = self.term.style
    width = self._text_width ()
    stats = session.stats (now)
    if limit is not None:
      remaining = max (0, limit - session.elapsed (now))
      clock = "%2.0fs left" % remaining
    else:
      clock = "%4.0fs" % stats["seconds"]
    header = s (lesson, "1", "36") + s ("  [%s]" % self.mode, "33")
    live = ("%s   %5.1f wpm   %5.1f%% accuracy   Esc to stop"
            % (clock, stats["wpm_net"], stats["accuracy"] * 100))
    rows = [header, s (live, "2"), ""]
    rows += ["  " + line for line in
             render_text (session, width, s, missed)]
    out = [move_to (1, 1)]
    for row in rows:
      out.append (row + CLEAR_TO_EOL + "\n")
    out.append (CSI_ERASE_BELOW)
    self.term.write ("".join (out))
    self.term.flush ()

  def _result (self, lesson, session, saved):
    """Show the outcome of a drill and wait for acknowledgement."""
    s = self.term.style
    stats = session.stats ()
    lines = [s ("Result: %s" % lesson, "1", "36"), "",
             "  " + format_stats (stats),
             "  %d keystrokes, %d errors, %d left uncorrected"
             % (stats["keystrokes"], stats["errors"],
                stats["uncorrected"]), ""]
    misses = sorted (((e, k) for k, (a, e, _) in
                      session.key_stats ().items () if e),
                     reverse=True)[:5]
    if misses:
      lines.append ("  Most-missed keys: " + "  ".join (
        "%s x%d" % (repr (k), e) for e, k in misses))
      lines.append ("")
    lines.append ("  " + (s ("Saved to history.", "32") if saved
                          else s ("Not saved (abandoned).", "2")))
    lines += ["", "Press any key."]
    self._screen (lines)
    self._wait_key ()

  # -- history ----------------------------------------------------------

  def history (self):
    """Show recent sessions, a speed sparkline, and weak keys."""
    s = self.term.style
    rows = self.store.recent_sessions (limit=15)
    lines = [s ("History", "1", "36"), ""]
    if not rows:
      lines.append ("  No sessions yet.")
    else:
      lines.append ("  %-20s %-28s %6s %7s"
                    % ("When (UTC)", "Lesson", "WPM", "Acc."))
      for r in rows:
        lines.append ("  %-20s %-28.28s %6.1f %6.1f%%"
                      % (r["started_at"], r["lesson"], r["wpm_net"],
                         r["accuracy"] * 100))
      lines += ["", "  Net WPM trend:  "
                + sparkline ([r["wpm_net"] for r in rows])]
      first, best = self.store.best_baseline ()
      if first is not None:
        lines.append ("  Baseline: first %.1f wpm, best %.1f wpm"
                      % (first["wpm_net"], best["wpm_net"]))
      weak = self.store.weakest_keys ()
      if weak:
        lines.append ("  Weakest keys:   " + "  ".join (
          "%s %.0f%%" % (repr (k), rate * 100) for k, rate in weak))
    lines += ["", "Press any key."]
    self._screen (lines)
    self._wait_key ()


#: Erase from the cursor to the end of the screen (ECMA-48 ED 0), used
#: after an in-place repaint in case the text grew shorter.
CSI_ERASE_BELOW = "\x1b[J"
