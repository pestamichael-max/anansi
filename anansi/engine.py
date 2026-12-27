"""Pure model of a single typing drill and its measurements.

Purpose
    Hold the state of one drill -- the target text, what has been typed,
    every keystroke with its timestamp -- and derive from it the figures
    by which progress is judged.  Nothing here touches the screen, the
    keyboard, the clock or the disk; time is passed in by the caller,
    which renders the module deterministic and therefore testable.

Design
    Two modes are supported:

    * STRICT -- a wrong key is recorded as an error but does not advance
      the cursor; the typist must strike the right key to proceed.  This
      trains accuracy first, which is the sounder order of instruction.
    * FREE -- every key advances; wrong characters stand until erased
      with Backspace, as in ordinary typing.

    Every character keystroke is logged as a ``Keystroke``.  From the log
    are computed per-key and per-bigram attempt, error and latency totals,
    which the store persists and the adaptive lesson later consults.

Metrics (conventions)
    * One "word" is five keystrokes, the long-standing typing-test
      convention, so that speeds are comparable across texts.
    * Gross WPM = (characters typed / 5) / minutes.
    * Net WPM = gross WPM - (uncorrected errors / minutes), floored at 0.
    * Accuracy = correct character keystrokes / all character
      keystrokes (Backspace excluded), so a struck-and-corrected error
      still counts against accuracy, as it ought.

Sources
    The five-character word and the gross/net distinction follow the
    customary definitions used by typing examinations; see e.g. the
    "Words per minute" entry in Wikipedia for a summary.
"""

STRICT = "strict"
FREE = "free"


class Keystroke:
  """One character keystroke: what was wanted, what came, and when."""

  __slots__ = ("expected", "typed", "time", "correct", "previous")

  def __init__ (self, expected, typed, time, previous):
    """Record a keystroke.

    EXPECTED is the target character at the cursor, TYPED the character
    struck, TIME the caller's clock in seconds, and PREVIOUS the target
    character immediately before the cursor ("" at the start), which
    lets the keystroke be attributed to a bigram.
    """
    self.expected = expected
    self.typed = typed
    self.time = time
    self.correct = expected == typed
    self.previous = previous


class Session:
  """State and measurement of one drill over a fixed target text."""

  def __init__ (self, target, mode=STRICT):
    """Begin a session over TARGET (a non-empty string) in MODE."""
    if not target:
      raise ValueError ("target text must not be empty")
    if mode not in (STRICT, FREE):
      raise ValueError ("unknown mode: %r" % (mode,))
    self.target = target
    self.mode = mode
    #: Characters currently standing in the typed buffer.
    self.typed = []
    #: Chronological log of character keystrokes.
    self.keystrokes = []
    self.start_time = None
    self.end_time = None

  # -- feeding ----------------------------------------------------------

  @property
  def position (self):
    """Index into TARGET of the next character to be typed."""
    return len (self.typed)

  @property
  def finished (self):
    """True once the whole target has been typed."""
    return self.position >= len (self.target)

  def type_char (self, ch, now):
    """Apply printable character CH struck at time NOW.

    Returns True if the keystroke was correct.  Keystrokes after the
    session has finished are ignored and return False.
    """
    if self.finished:
      return False
    if self.start_time is None:
      # The clock starts on the first keystroke, not when the text is
      # shown, so reading time before beginning is not penalised.
      self.start_time = now
    pos = self.position
    expected = self.target[pos]
    previous = self.target[pos - 1] if pos > 0 else ""
    stroke = Keystroke (expected, ch, now, previous)
    self.keystrokes.append (stroke)
    if stroke.correct or self.mode == FREE:
      self.typed.append (ch)
    if self.finished:
      self.end_time = now
    return stroke.correct

  def backspace (self):
    """Erase the last typed character (FREE mode only; a no-op in STRICT,
    where wrong characters never enter the buffer)."""
    if self.mode == FREE and self.typed and not self.finished:
      self.typed.pop ()

  def stop (self, now):
    """End the session early (timeout or user request) at time NOW."""
    if self.end_time is None:
      self.end_time = now

  # -- measurement ------------------------------------------------------

  def elapsed (self, now=None):
    """Seconds from first keystroke to end (or to NOW if still running)."""
    if self.start_time is None:
      return 0.0
    end = self.end_time if self.end_time is not None else now
    if end is None:
      return 0.0
    return max (0.0, end - self.start_time)

  def uncorrected_errors (self):
    """Count wrong characters still standing in the buffer."""
    return sum (1 for i, ch in enumerate (self.typed)
                if ch != self.target[i])

  def stats (self, now=None):
    """Return a dict of the session's summary figures.

    Keys: chars, keystrokes, errors, uncorrected, seconds, wpm_gross,
    wpm_net, accuracy (0..1).  Speeds are 0 for sessions under one
    second, where the arithmetic would be meaningless.
    """
    seconds = self.elapsed (now)
    chars = len (self.typed)
    strokes = len (self.keystrokes)
    errors = sum (1 for k in self.keystrokes if not k.correct)
    uncorrected = self.uncorrected_errors ()
    if seconds >= 1.0:
      minutes = seconds / 60.0
      gross = (chars / 5.0) / minutes
      net = max (0.0, gross - uncorrected / minutes)
    else:
      gross = net = 0.0
    accuracy = (strokes - errors) / strokes if strokes else 1.0
    return {
      "chars": chars,
      "keystrokes": strokes,
      "errors": errors,
      "uncorrected": uncorrected,
      "seconds": seconds,
      "wpm_gross": gross,
      "wpm_net": net,
      "accuracy": accuracy,
    }

  def key_stats (self):
    """Aggregate per expected character: {char: [attempts, errors, ms]}.

    The latency (ms) is summed over correct keystrokes only, measured
    from the preceding correct keystroke, so that hesitation before a
    key is charged to that key.
    """
    return self._aggregate (lambda k: k.expected)

  def bigram_stats (self):
    """Aggregate per bigram (previous + expected), as for ``key_stats``.

    Keystrokes at the very start of the text, which have no predecessor,
    are omitted.
    """
    return self._aggregate (lambda k: k.previous + k.expected
                            if k.previous else None)

  def _aggregate (self, keyfunc):
    """Shared tally behind ``key_stats`` and ``bigram_stats``.

    KEYFUNC maps a Keystroke to its grouping key, or None to skip it.
    """
    table = {}
    last_correct = None
    for k in self.keystrokes:
      key = keyfunc (k)
      latency = 0
      if k.correct:
        if last_correct is not None:
          latency = int (round ((k.time - last_correct) * 1000))
        last_correct = k.time
      if key is None:
        continue
      row = table.setdefault (key, [0, 0, 0])
      row[0] += 1
      if not k.correct:
        row[1] += 1
      else:
        row[2] += latency
    return table
