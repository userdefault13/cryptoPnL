#!/usr/bin/env bash
# Snapshot of docs/evidence for p5_1_test.sh's dirty check: git status plus the content md5 of every file, so a change to a file that
# was already modified (e.g. the reqlog header p5_1_test.sh writes itself) is also seen. Sourced by scripts/p5_1_test.sh.
ev_snapshot() { git status --porcelain docs/evidence; (cd docs/evidence && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 md5sum 2>/dev/null); }
