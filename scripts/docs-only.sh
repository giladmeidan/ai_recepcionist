#!/bin/sh
# Reads changed file paths, one per line, on stdin. Exits 0 when every path is documentation
# that no test, script or build reads, so CI may skip the stack and `make verify` (owner decision,
# 2026-11-29). Exits 1 otherwise, and for an empty list. POSIX sh.
#
# Fast path: HANDOFF.md, CLAUDE.md, any README.md, tasks/**, .claude/**/*.md, and docs/** except
# docs/architecture/** and docs/runbooks/**, which tests read (test_import_boundaries.py reads
# overview.md; test_worker_process.py reads the job-queue runbook).
# apps/api/tests/test_docs_only.py keeps this list and those reads in step.

seen=0
while IFS= read -r path; do
  [ -z "$path" ] && continue
  seen=1
  case "$path" in
    docs/architecture/* | docs/runbooks/*) exit 1 ;;
    HANDOFF.md | CLAUDE.md | README.md | */README.md | tasks/* | docs/*) ;;
    .claude/*.md) ;;
    *) exit 1 ;;
  esac
done
[ "$seen" -eq 1 ]
