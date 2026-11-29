#!/bin/sh
# The single quality gate. Runs each stage in order and stops at the first failure.
# POSIX sh. Each stage is a make target, so you can run any one of them alone (except
# tenant-isolation, see run_command_stage).

run_stage() {
  stage=$1
  printf '\n== %s ==\n' "$stage"
  # MAKEFLAGS is cleared so flags such as -i or -k on the outer make cannot turn a failing stage
  # into a pass; ${MAKE} is the make that was invoked.
  if ! MAKEFLAGS= "${MAKE:-make}" --no-print-directory "$stage"; then
    printf '\nRESULT: fail at %s\n' "$stage"
    exit 1
  fi
}

# A stage that is not a make target. `tenant-isolation` runs its commands here because the
# Makefile belongs to another task (T034); a later task adds `make tenant-isolation` and
# switches this stage to run_stage. Same header and same `RESULT: fail at <stage>` line.
run_command_stage() {
  stage=$1
  shift
  printf '\n== %s ==\n' "$stage"
  if ! "$@"; then
    printf '\nRESULT: fail at %s\n' "$stage"
    exit 1
  fi
}

# The tenant-isolation stage (T009). Like `make integration`: mypy first (`make typecheck`
# does not cover tests/), then pytest, which fails and never skips when Postgres is down.
tenant_isolation() {
  uv run --locked --all-packages mypy tests/tenant-isolation &&
    uv run --locked --all-packages pytest tests/tenant-isolation -rs
}

# A stage that does not exist yet. The task that delivers it replaces this line with a real stage.
skip_stage() {
  printf '\n== %s ==\nSKIP %s - not implemented yet, delivered by %s\n' "$1" "$1" "$2"
}

run_stage doctor
run_stage lint
run_stage typecheck
run_stage imports
run_stage test
run_stage secrets-guard
run_stage secrets
run_stage integration
run_command_stage tenant-isolation tenant_isolation
run_stage contract-check
skip_stage "LLM replay" T104
run_stage build

printf '\nRESULT: pass\n'
