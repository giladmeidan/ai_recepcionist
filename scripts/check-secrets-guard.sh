#!/bin/sh
# Regression check of the shallow-clone guard of `make secrets` (T021, checked by T023).
# POSIX sh. Runs `make secrets` from this working tree's Makefile (uncommitted edits included)
# in throw-away fixtures, with a fake gitleaks first on PATH that records each call:
#   full clone          the guard lets the scan run: exit 0, gitleaks called once. This
#                       positive control proves the fake is the gitleaks the recipe calls, so
#                       the "not called" checks below cannot pass vacuously.
#   shallow clone       the guard stops: non-zero exit, its message, gitleaks never called.
#   not a repository    the guard stops: non-zero exit, its message, gitleaks never called.
#   git cannot answer   a fake git that answers `rev-parse --is-shallow-repository` like git
#                       older than 2.15 (prints the option back), or fails with no output, in
#                       a full repository: the guard stops the same way. This is what proves
#                       the guard accepts only an exact "false", not merely a non-empty answer.
# The fake gitleaks exits 0, so a broken guard would look like a passing scan; the exit code
# alone catches it. Needs no network and never runs the real gitleaks. The fakes' PATH is set
# only for the child make calls, so the real `secrets` stage of make verify never sees them.

# A CDPATH entry would make `cd` print the directory and change the result of $(cd ...).
unset CDPATH

repo=$(cd "$(dirname "$0")/.." && pwd -P) || exit 1
makefile="$repo/Makefile"
make_cmd=${MAKE:-make}

real_git=$(command -v git) || {
  echo "FAIL setup: git not found" >&2
  exit 1
}

tmp=$(mktemp -d "${TMPDIR:-/tmp}/aibos-secrets-guard.XXXXXX") || {
  echo "secrets-guard: could not create a temp dir" >&2
  exit 1
}
trap 'rm -rf "$tmp"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# The physical path (macOS /var is a symlink), for GIT_CEILING_DIRECTORIES. On failure $tmp
# keeps the mktemp path, so the EXIT trap still removes it.
tmp_physical=$(cd "$tmp" && pwd -P) || exit 1
tmp=$tmp_physical

# No user or system git config file (hooks, signing, identity, templates) can touch the
# fixtures: the global and system files are switched off. Config passed in the environment
# (`git -c` from a parent git, GIT_CONFIG_COUNT with its GIT_CONFIG_KEY_n/VALUE_n pairs, which
# git ignores once the count is unset) and the variables that point git at another repository
# are cleared too.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
  GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CEILING_DIRECTORIES GIT_TEMPLATE_DIR \
  GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT GIT_CONFIG

# The fakes take their paths from the environment, not from text pasted into them, so no
# character in TMPDIR can break or inject into them.
AIBOS_GUARD_CALLS="$tmp/gitleaks-calls"
AIBOS_GUARD_REAL_GIT=$real_git
AIBOS_GUARD_GIT_MODE=
export AIBOS_GUARD_CALLS AIBOS_GUARD_REAL_GIT AIBOS_GUARD_GIT_MODE
mkdir "$tmp/shim" "$tmp/oldgit"
cat >"$tmp/shim/gitleaks" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >>"$AIBOS_GUARD_CALLS"
exit 0
EOF
# git older than 2.15 does not know --is-shallow-repository: rev-parse prints it back and
# exits 0 (mode "echo"). Mode "fail" is a git that prints nothing and fails. Every other git
# call goes to the real git.
cat >"$tmp/oldgit/git" <<'EOF'
#!/bin/sh
for arg in "$@"; do
  if [ "$arg" = "--is-shallow-repository" ]; then
    if [ "$AIBOS_GUARD_GIT_MODE" = "echo" ]; then
      printf '%s\n' "$arg"
      exit 0
    fi
    exit 128
  fi
done
exec "$AIBOS_GUARD_REAL_GIT" "$@"
EOF
chmod +x "$tmp/shim/gitleaks" "$tmp/oldgit/git"

failed=0
fail() {
  printf 'FAIL %s: %s\n' "$1" "$2"
  printf '%s\n' "$out" | sed 's/^/       | /'
  failed=1
}
call_count() {
  if [ -f "$AIBOS_GUARD_CALLS" ]; then
    wc -l <"$AIBOS_GUARD_CALLS" | tr -d ' '
  else
    echo 0
  fi
}
# run_secrets <dir> [<extra PATH dir>]: sets $out (stdout and stderr) and $status of
# `make secrets` in <dir>.
run_secrets() {
  rm -f "$AIBOS_GUARD_CALLS"
  out=$(MAKEFLAGS= PATH="$tmp/shim:${2:+$2:}$PATH" "$make_cmd" --no-print-directory \
    -C "$1" -f "$makefile" secrets 2>&1)
  status=$?
}
# expect_refused <case> <message>: the guard must stop with <message> and run no gitleaks.
expect_refused() {
  n=$(call_count)
  if [ "$status" -eq 0 ] || [ "$n" -ne 0 ]; then
    fail "$1" "make secrets exited $status (expected non-zero) and called gitleaks $n times (expected never)"
  elif ! printf '%s\n' "$out" | grep -q "$2"; then
    fail "$1" "the output does not say '$2'"
  else
    echo "ok   $1: make secrets exited $status, said '$2', gitleaks not run"
  fi
}
git_commit() {
  git -C "$1" -c user.name=secrets-guard -c user.email=secrets-guard@example.invalid \
    commit --quiet --no-verify -m "$2"
}

# The fixture: a small, self-contained repository with two commits and no secrets.
full="$tmp/full"
if ! git -c init.defaultBranch=main init --quiet "$full" ||
  ! { echo one >"$full/a.txt" && git -C "$full" add a.txt && git_commit "$full" one; } ||
  ! { echo two >"$full/b.txt" && git -C "$full" add b.txt && git_commit "$full" two; }; then
  echo "FAIL setup: could not build the fixture repository"
  exit 1
fi

# 1. Full clone (positive control).
run_secrets "$full"
n=$(call_count)
if [ "$status" -ne 0 ] || [ "$n" -ne 1 ]; then
  fail "full clone" "make secrets exited $status (expected 0) and called gitleaks $n times (expected once; does the recipe still call gitleaks?)"
else
  echo "ok   full clone: make secrets exited 0 and ran gitleaks once"
fi

# 2. Shallow clone. The file:// form makes --depth take effect on a local clone.
shallow="$tmp/shallow"
out=$(git clone --quiet --depth 1 "file://$full" "$shallow" 2>&1)
if [ "$(git -C "$shallow" rev-parse --is-shallow-repository 2>/dev/null)" != "true" ]; then
  fail "shallow clone" "the fixture clone is not shallow"
else
  run_secrets "$shallow"
  expect_refused "shallow clone" "this clone is shallow"
fi

# 3. Not a repository. The ceiling stops git finding a repository in a parent directory.
norepo="$tmp/norepo"
mkdir "$norepo"
GIT_CEILING_DIRECTORIES=$tmp
export GIT_CEILING_DIRECTORIES
run_secrets "$norepo"
unset GIT_CEILING_DIRECTORIES
expect_refused "not a repository" "could not confirm a full git history"

# 4. Git cannot answer, in the full repository that case 1 scans. If the fake git were not
#    the one the recipe calls, the real git would answer "false" and gitleaks would run, so
#    these cases cannot pass vacuously.
AIBOS_GUARD_GIT_MODE=echo
run_secrets "$full" "$tmp/oldgit"
expect_refused "git cannot answer (older than 2.15, prints the option back)" \
  "could not confirm a full git history"
AIBOS_GUARD_GIT_MODE=fail
run_secrets "$full" "$tmp/oldgit"
expect_refused "git cannot answer (fails with no output)" "could not confirm a full git history"

if [ "$failed" -ne 0 ]; then
  echo "secrets-guard: fail"
  exit 1
fi
echo "secrets-guard: pass"
