# Desktop migration log

Append-only; written by `scripts\work.cmd`. One line per claim, finish or release.

2026-12-13T10:29:44+00:00 CLAIM P01-01 by work-selector (job mig_P01-01)
2026-12-13T10:30:21+00:00 DONE P01-01 by mohit — sqlite snapshot 38,506,496 B sha256 39d5d6cf... integrity ok (2,949 articles / 2,664 events / 41 briefs) and 354-file source+content archive sha256 1401bf07..., both in C:\LexBrief-backups, listed in docs\DESKTOP_MIGRATION.md
2026-12-13T10:31:19+00:00 CLAIM P01-02 by work-selector (job mig_P01-02)
2026-12-13T10:34:01+00:00 DONE P01-02 by mohit — docs\DESKTOP_MIGRATION.md maps 122 CLI verbs, 66 panel routes and 105 service modules onto the spec's 25 workspaces; .scratch\p01_02_inventory.py re-parses decorators and parsers and exits non-zero on any unmapped item (exit 0 here), and five workspaces are recorded as having no surface yet rather than as empty rows
2026-12-13T10:35:15+00:00 CLAIM P01-03 by work-selector (job mig_P01-03)
2026-12-13T10:36:17+00:00 DONE P01-03 by mohit — 19 templates, 2 static files, 4 cookie/credential records and 16 loopback-bearing runtime files are each mapped to a destination with a replacement or stays-CLI decision; .scratch\p01_03_inventory.py compares the tables with the filesystem and panel.py and exits non-zero on drift (exit 0); it separates the loopback that must survive (Ollama, OAuth callbacks, policy, tests) from the panel server that retires
2026-12-13T10:36:24+00:00 CLAIM P01-05 by work-selector (job mig_P01-05)
2026-12-13T10:37:31+00:00 DONE P01-05 by mohit — DESKTOP_MIGRATION.md P01-05: Python 3.11.9, Win 11 build 22631, i5-7300U 2c/4t, 8073.1 MB RAM, disk 255.0/81.5/173.6 GB measured 2026-12-13 16:07 IST; GPU read via Win32_VideoController because sysinfo has no GPU detection
2026-12-13T10:37:55+00:00 CLAIM P01-04 by work-selector (job mig_P01-04)
2026-12-13T10:38:51+00:00 DONE P01-04 by mohit — DESKTOP_MIGRATION.md P01-04 measured 2026-12-13 16:08 IST with .venv python: 0 unresolved imports over 155 files, 1 unimportable (lexbrief.__main__ SystemExit 2 by design as the -m entry), 10 TODO hits all TODO.md names with FIXME/XXX/HACK at zero; scan in .scratch/p01_04_census.py
2026-12-13T10:41:22+00:00 CLAIM P01-06 by work-selector (job mig_P01-06)
2026-12-13T10:41:22+00:00 DONE P01-06 by mohit — DESKTOP_MIGRATION.md P01-06 answers spec sections 4-9 with decisions: preserve rules, layers A-D (PySide6 UI with a no-WebEngine test; services behind parity tests), shell and 25-workspace order, measured hardware and the single-model/RAM-floor rules, budget constants 1000/640/800 over the current 0.0 free-only default, DPAPI credentials, and the LOCALAPPDATA layout with a copy-first import that leaves the original as rollback
2026-12-13T11:32:11+00:00 CLAIM P02-01 by work-selector (job mig_P02-01)
