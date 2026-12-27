# Anansi (GH-ANANSI-001) — Minimum Design Specification

Version 0.1.0 · 2026-12-04

| Field | Specification |
| --- | --- |
| Purpose | Raise the user's typing speed through touch-typing instruction and measured practice. |
| Form | Python terminal application. |
| Platforms | Windows and Linux; one source tree, unaltered. |
| Dependencies | Python standard library only. `curses` rejected because Windows lacks it without an extra install (decided 2026-12-04). |
| Data | One local SQLite file per installation. No syncing; no installation knows of another (decided 2026-12-04). |
| Change log | Schema migrations recorded in `schema_log` with ISO 8601 UTC timestamps; project ChangeLog in GNU format with ISO dates. |
| Standards | GNU coding practices for CLI behaviour (`--help`, `--version`, `program: message` diagnostics, exit statuses); audit-grade docstrings and comments throughout. |
| Features | 14-stage QWERTY curriculum; common words; prose passages; adaptive weak-bigram drill; 60 s baseline test; strict and free modes; history with WPM sparkline, weakest keys, first vs best baseline. |
| Metrics | Five keystrokes = one word; gross WPM, net WPM (minus uncorrected errors per minute), accuracy = correct ÷ all character keystrokes. |
| Acceptance | 23 unit tests pass; scripted end-to-end drill saves a session; real pseudo-terminal run on Linux exits 0 without traceback. |
| Known gaps | Windows code path written to documented `msvcrt`/console APIs but not yet run on a Windows machine; non-QWERTY layouts unsupported; no session-length setting. |
| Out of scope | GUI, cloud or cross-machine sync, third-party libraries. |
