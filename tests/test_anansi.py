"""Unit tests for Anansi's pure logic: engine, lessons, store, renderer.

Purpose
    Verify the arithmetic of the metrics, the behaviour of both drill
    modes, the curriculum's key discipline, the persistence round trip
    with its ISO 8601 schema log, and the text-wrapping invariants on
    which the renderer depends.

Design
    Standard-library ``unittest`` only.  Time is injected as plain
    numbers, randomness is seeded, and the database is in memory, so
    every test is deterministic and leaves nothing on disk.

Run with:  python -m unittest discover -s tests
"""

import os
import random
import re
import unittest

from anansi import engine, lessons, store, terminal, ui


def plain (text, *codes):
  """Style function that ignores codes, for colour-free rendering."""
  return text


class EngineTests (unittest.TestCase):
  """Drill-session state and metrics."""

  def test_strict_mode_does_not_advance_on_error (self):
    s = engine.Session ("ab", engine.STRICT)
    self.assertFalse (s.type_char ("x", 0.0))
    self.assertEqual (s.position, 0)
    self.assertTrue (s.type_char ("a", 0.5))
    self.assertTrue (s.type_char ("b", 1.0))
    self.assertTrue (s.finished)
    self.assertEqual (s.uncorrected_errors (), 0)

  def test_free_mode_lets_errors_stand_and_backspace_erases (self):
    s = engine.Session ("ab", engine.FREE)
    s.type_char ("x", 0.0)
    self.assertEqual (s.position, 1)
    self.assertEqual (s.uncorrected_errors (), 1)
    s.backspace ()
    self.assertEqual (s.position, 0)
    s.type_char ("a", 0.5)
    s.type_char ("b", 1.0)
    self.assertEqual (s.uncorrected_errors (), 0)

  def test_wpm_uses_five_character_words (self):
    # 60 correct characters in 60 seconds = 12 words / 1 minute.
    s = engine.Session ("a" * 61, engine.STRICT)
    for i in range (61):
      s.type_char ("a", float (i))
    st = s.stats ()
    self.assertAlmostEqual (st["seconds"], 60.0)
    self.assertAlmostEqual (st["wpm_gross"], 61 / 5.0)
    self.assertAlmostEqual (st["accuracy"], 1.0)

  def test_net_wpm_subtracts_uncorrected_errors_per_minute (self):
    s = engine.Session ("abcdefghij", engine.FREE)
    for i, ch in enumerate ("abcdefghiX"):
      s.type_char (ch, i * 6.0 + 6.0)  # last stroke at t = 60
    s.start_time = 0.0
    st = s.stats ()
    self.assertAlmostEqual (st["wpm_gross"], 2.0)   # 10 chars / 5 / 1 min
    self.assertAlmostEqual (st["wpm_net"], 1.0)     # minus 1 error / min

  def test_accuracy_counts_corrected_errors (self):
    s = engine.Session ("a", engine.STRICT)
    s.type_char ("x", 0.0)
    s.type_char ("a", 1.0)
    self.assertAlmostEqual (s.stats ()["accuracy"], 0.5)

  def test_bigram_stats_attribute_errors_and_latency (self):
    s = engine.Session ("ab", engine.STRICT)
    s.type_char ("a", 0.0)
    s.type_char ("x", 0.1)
    s.type_char ("b", 0.4)
    self.assertEqual (s.bigram_stats (), {"ab": [2, 1, 400]})
    self.assertEqual (s.key_stats ()["b"], [2, 1, 400])

  def test_rejects_empty_target_and_bad_mode (self):
    with self.assertRaises (ValueError):
      engine.Session ("")
    with self.assertRaises (ValueError):
      engine.Session ("a", "bogus")


class LessonTests (unittest.TestCase):
  """Curriculum discipline and text generation."""

  def test_every_lowercase_stage_uses_only_admitted_keys (self):
    rng = random.Random (1)
    for index, (_, new) in enumerate (lessons.STAGES):
      if index >= 11:
        break  # capitals/punctuation stages decorate full vocabulary
      allowed = lessons.stage_keys (index)
      for _ in range (20):
        text = lessons.stage_text (index, rng)
        self.assertTrue (set (text) <= allowed,
                         "stage %d leaked %r"
                         % (index, set (text) - allowed))

  def test_home_row_stage_is_home_row_only (self):
    self.assertEqual (lessons.stage_keys (0), set ("asdfjkl; "))

  def test_adaptive_prefers_words_with_weak_bigrams (self):
    text = lessons.adaptive_text (["th"], random.Random (2), count=10)
    self.assertTrue (all ("th" in w for w in text.split ()))

  def test_adaptive_falls_back_when_nothing_matches (self):
    text = lessons.adaptive_text (["qz"], random.Random (3), count=5)
    self.assertEqual (len (text.split ()), 5)

  def test_passages_are_typeable_ascii (self):
    for p in lessons.PASSAGES + lessons.PANGRAMS:
      self.assertTrue (all (32 <= ord (c) < 127 for c in p), p)


class StoreTests (unittest.TestCase):
  """Persistence, migrations and the ISO 8601 schema log."""

  def setUp (self):
    self.db = store.Store (":memory:")

  def tearDown (self):
    self.db.close ()

  def test_schema_log_records_iso_8601_utc (self):
    log = self.db.schema_log ()
    self.assertEqual (len (log), len (store.MIGRATIONS))
    self.assertRegex (log[0]["applied_at"],
                      r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

  def test_migrations_are_idempotent (self):
    self.db._migrate ()
    self.assertEqual (len (self.db.schema_log ()), len (store.MIGRATIONS))

  def test_save_and_query_round_trip (self):
    for _ in range (3):
      s = engine.Session ("the then", engine.STRICT)
      t = 0.0
      for ch in "the then":
        if ch == "h":
          s.type_char ("j", t)  # a habitual miss on h
          t += 0.2
        s.type_char (ch, t)
        t += 0.2
      self.db.save_session ("Common words", s)
    rows = self.db.recent_sessions ()
    self.assertEqual (len (rows), 3)
    self.assertIn ("th", self.db.weakest_bigrams ())
    self.assertEqual (self.db.weakest_keys ()[0][0], "h")

  def test_empty_session_is_not_saved (self):
    s = engine.Session ("abc")
    self.assertIsNone (self.db.save_session ("x", s))


class RenderTests (unittest.TestCase):
  """Pure rendering helpers."""

  def test_wrap_spans_cover_text_exactly (self):
    text = lessons.common_words_text (random.Random (4), count=60)
    for width in (20, 33, 72):
      spans = ui.wrap_spans (text, width)
      self.assertEqual ("".join (text[a:b] for a, b in spans), text)
      self.assertTrue (all (b - a <= width for a, b in spans))

  def test_render_marks_cursor_and_wrong_space (self):
    s = engine.Session ("a b", engine.FREE)
    s.type_char ("a", 0.0)
    lines = ui.render_text (s, 40, plain)
    self.assertEqual (lines, ["a·b"])

  def test_sparkline_scales_to_range (self):
    self.assertEqual (ui.sparkline ([0, 7]), "▁█")
    self.assertEqual (ui.sparkline ([]), "")


@unittest.skipIf (terminal.IS_WINDOWS, "POSIX input only")
class PosixInputTests (unittest.TestCase):
  """Keys which arrive together must all be delivered, in order."""

  def keys (self, data):
    """Return every key read from a pipe holding DATA."""
    reader, writer = os.pipe ()
    try:
      os.write (writer, data)
      term = terminal.Terminal (colour=False)
      term._fd = reader
      found = []
      while True:
        key = term.read_key (0.01)
        if key is None:
          return found
        found.append (key)
    finally:
      os.close (reader)
      os.close (writer)

  def test_keys_arriving_together_are_all_kept (self):
    self.assertEqual (self.keys (b"the quick"), list ("the quick"))

  def test_escape_sequences_do_not_swallow_neighbours (self):
    self.assertEqual (self.keys (b"a\x1b[Ab\x1b[1;5Cc\x1bOPd"),
                      ["a", terminal.KEY_OTHER, "b", terminal.KEY_OTHER,
                       "c", terminal.KEY_OTHER, "d"])
    self.assertEqual (self.keys (b"\x1b"), [terminal.KEY_ESCAPE])

  def test_multibyte_characters (self):
    self.assertEqual (self.keys ("é€x".encode ("utf-8")), ["é", "€", "x"])

  def test_invalid_byte_is_skipped_alone (self):
    self.assertEqual (self.keys (b"\xffab"), [terminal.KEY_OTHER, "a", "b"])


if __name__ == "__main__":
  unittest.main ()
