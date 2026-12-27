"""SQLite persistence for sessions and per-key/per-bigram statistics.

Purpose
    Keep a durable, local history of every completed drill so that
    progress can be charted and weaknesses identified across weeks.

Design
    One SQLite file per installation, located by default in the
    platform's per-user data directory:

        Windows: %APPDATA%\\anansi\\anansi.sqlite3
        Linux:   $XDG_DATA_HOME/anansi/anansi.sqlite3
                 (default ~/.local/share/anansi/anansi.sqlite3)

    The ``--db`` option overrides this.  No other installation is
    consulted or known of.

    Schema changes are applied by numbered migrations.  Each application
    is recorded in ``schema_log`` with an ISO 8601 timestamp in UTC
    (``YYYY-MM-DDThh:mm:ssZ``), giving an auditable change log of the
    database's own structure, as G&H standards require.  All other
    timestamps are stored in the same ISO 8601 form.

Sources
    * ISO 8601-1:2019, Date and time -- representations for information
      interchange (extended format, UTC designator "Z").
    * XDG Base Directory Specification (freedesktop.org) for
      $XDG_DATA_HOME.
    * Python documentation, ``sqlite3``.
"""

import datetime
import os
import sqlite3

#: Ordered migrations: (version, description, SQL script).
MIGRATIONS = (
  (1, "Initial schema: sessions, key_stats, bigram_stats", """
    CREATE TABLE sessions (
      id          INTEGER PRIMARY KEY,
      started_at  TEXT NOT NULL,   -- ISO 8601 UTC
      lesson      TEXT NOT NULL,
      mode        TEXT NOT NULL,
      chars       INTEGER NOT NULL,
      keystrokes  INTEGER NOT NULL,
      errors      INTEGER NOT NULL,
      uncorrected INTEGER NOT NULL,
      seconds     REAL NOT NULL,
      wpm_gross   REAL NOT NULL,
      wpm_net     REAL NOT NULL,
      accuracy    REAL NOT NULL
    );
    CREATE TABLE key_stats (
      session_id  INTEGER NOT NULL REFERENCES sessions (id),
      key         TEXT NOT NULL,
      attempts    INTEGER NOT NULL,
      errors      INTEGER NOT NULL,
      latency_ms  INTEGER NOT NULL
    );
    CREATE TABLE bigram_stats (
      session_id  INTEGER NOT NULL REFERENCES sessions (id),
      bigram      TEXT NOT NULL,
      attempts    INTEGER NOT NULL,
      errors      INTEGER NOT NULL,
      latency_ms  INTEGER NOT NULL
    );
    CREATE INDEX bigram_stats_bigram ON bigram_stats (bigram);
  """),
)


def utc_now_iso ():
  """Return the current UTC time as ISO 8601 extended, e.g.
  2026-12-04T18:05:00Z."""
  now = datetime.datetime.now (datetime.timezone.utc)
  return now.strftime ("%Y-%m-%dT%H:%M:%SZ")


def default_db_path ():
  """Return the platform-appropriate default database path."""
  if os.name == "nt":
    base = os.environ.get ("APPDATA") or os.path.expanduser ("~")
  else:
    base = (os.environ.get ("XDG_DATA_HOME")
            or os.path.join (os.path.expanduser ("~"), ".local", "share"))
  return os.path.join (base, "anansi", "anansi.sqlite3")


class Store:
  """Thin wrapper over one SQLite connection with migrations applied."""

  def __init__ (self, path):
    """Open (creating if need be) the database at PATH and migrate it.

    PATH may be ":memory:" for tests.
    """
    if path != ":memory:":
      directory = os.path.dirname (os.path.abspath (path))
      os.makedirs (directory, exist_ok=True)
    self.path = path
    self.conn = sqlite3.connect (path)
    self.conn.row_factory = sqlite3.Row
    self._migrate ()

  def close (self):
    """Close the underlying connection."""
    self.conn.close ()

  # -- schema -----------------------------------------------------------

  def _migrate (self):
    """Apply, in order, every migration not yet logged in schema_log."""
    with self.conn:
      self.conn.execute (
        "CREATE TABLE IF NOT EXISTS schema_log ("
        " version INTEGER PRIMARY KEY,"
        " applied_at TEXT NOT NULL,"      # ISO 8601 UTC
        " description TEXT NOT NULL)")
    applied = {row[0] for row in
               self.conn.execute ("SELECT version FROM schema_log")}
    for version, description, script in MIGRATIONS:
      if version in applied:
        continue
      # executescript commits implicitly, so the script and its log
      # entry are wrapped in one explicit transaction to keep them
      # atomic: a migration is either wholly applied and logged, or not.
      self.conn.executescript (
        "BEGIN;\n" + script +
        "\nINSERT INTO schema_log (version, applied_at, description)"
        " VALUES (%d, '%s', '%s');\nCOMMIT;"
        % (version, utc_now_iso (), description.replace ("'", "''")))

  def schema_log (self):
    """Return the schema change log as a list of Row objects."""
    return list (self.conn.execute (
      "SELECT version, applied_at, description FROM schema_log"
      " ORDER BY version"))

  # -- writing ----------------------------------------------------------

  def save_session (self, lesson, session, now_iso=None):
    """Persist SESSION (an engine.Session) under the label LESSON.

    Returns the new session id.  Sessions with no keystrokes are not
    worth recording and return None.
    """
    stats = session.stats ()
    if stats["keystrokes"] == 0:
      return None
    started = now_iso or utc_now_iso ()
    with self.conn:
      cur = self.conn.execute (
        "INSERT INTO sessions (started_at, lesson, mode, chars,"
        " keystrokes, errors, uncorrected, seconds, wpm_gross, wpm_net,"
        " accuracy) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (started, lesson, session.mode, stats["chars"],
         stats["keystrokes"], stats["errors"], stats["uncorrected"],
         stats["seconds"], stats["wpm_gross"], stats["wpm_net"],
         stats["accuracy"]))
      sid = cur.lastrowid
      self.conn.executemany (
        "INSERT INTO key_stats VALUES (?,?,?,?,?)",
        [(sid, k, a, e, ms)
         for k, (a, e, ms) in session.key_stats ().items ()])
      self.conn.executemany (
        "INSERT INTO bigram_stats VALUES (?,?,?,?,?)",
        [(sid, b, a, e, ms)
         for b, (a, e, ms) in session.bigram_stats ().items ()])
    return sid

  # -- reading ----------------------------------------------------------

  def recent_sessions (self, limit=20):
    """Return up to LIMIT sessions, oldest first (for charting)."""
    rows = list (self.conn.execute (
      "SELECT * FROM sessions ORDER BY id DESC LIMIT ?", (limit,)))
    rows.reverse ()
    return rows

  def weakest_bigrams (self, limit=5, min_attempts=5, recent=30):
    """Return up to LIMIT bigrams with the worst error rate.

    Only the last RECENT sessions are considered, so that weaknesses
    long since mended stop haunting the drills, and bigrams with fewer
    than MIN_ATTEMPTS attempts are ignored as statistically idle.
    Bigrams containing a space are included: the hop from a word's last
    letter to the space bar is a real motion worth drilling.
    """
    return [row[0] for row in self.conn.execute (
      "SELECT bigram, SUM(errors) * 1.0 / SUM(attempts) AS rate"
      " FROM bigram_stats"
      " WHERE session_id IN"
      "   (SELECT id FROM sessions ORDER BY id DESC LIMIT ?)"
      " GROUP BY bigram HAVING SUM(attempts) >= ? AND SUM(errors) > 0"
      " ORDER BY rate DESC, SUM(attempts) DESC LIMIT ?",
      (recent, min_attempts, limit))]

  def weakest_keys (self, limit=5, min_attempts=5, recent=30):
    """Return up to LIMIT (key, error_rate) pairs, worst first."""
    return [(row[0], row[1]) for row in self.conn.execute (
      "SELECT key, SUM(errors) * 1.0 / SUM(attempts) AS rate"
      " FROM key_stats"
      " WHERE session_id IN"
      "   (SELECT id FROM sessions ORDER BY id DESC LIMIT ?)"
      " GROUP BY key HAVING SUM(attempts) >= ? AND SUM(errors) > 0"
      " ORDER BY rate DESC LIMIT ?",
      (recent, min_attempts, limit))]

  def best_baseline (self):
    """Return the earliest and the best baseline-test session rows,
    as a (first, best) pair; either may be None."""
    first = self.conn.execute (
      "SELECT * FROM sessions WHERE lesson = 'Baseline test'"
      " ORDER BY id ASC LIMIT 1").fetchone ()
    best = self.conn.execute (
      "SELECT * FROM sessions WHERE lesson = 'Baseline test'"
      " ORDER BY wpm_net DESC LIMIT 1").fetchone ()
    return first, best
