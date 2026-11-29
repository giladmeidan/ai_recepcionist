#!/bin/sh
# Regression check of the shallow-clone guard of `make secrets` (T021, checked by T023).
# POSIX sh. Runs `make secrets` from this working tree's Makefile (uncommitted edits included)
# in three throw-away fixtures, with a fake gitleaks first on PATH that records each call:
#   full clone        the guard lets the scan run: exit 0, gitleaks called once. This positive
#                     control proves the fake is the gitleaks the recipe calls, so the
#                     "not called" checks below cannot pass vacuously.
#   shallow clone     the guard stops: non-zero exit, its message, gitleaks never called.
#   not a repository  the guard stops: non-zero exit, its message, gitleaks never called.
# The fake exits 0, so a broken guard would look like a passing scan; the exit code alone
# catches it. Needs no network and never runs the real gitleaks. The fake's PATH is set only
# for the child make calls, so the real `secrets` stage of make verify never sees it.

repo=$(cd "$(dirname "$0")/.." && pwd -P)
makefile="$repo/Makefile"
make_cmd=${MAKE:-make}

tmp=$(mktemp -d "${TMPDIR:-/tmp}/aibos-secrets-guard.XXXXXX") || {
  echo "secrets-guard: could not create a temp dir" >&2
  exit 1
}
tmp=$(cd "$tmp" && pwd -P)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# No user or system git config (hooks, signing, identity, templates) can touch the fixtures,
# and no outer git environment can redirect them.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY \
  GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CEILING_DIRECTORIES GIT_TEMPLATE_DIR

calls="$tmp/gitleaks-calls"
mkdir "$tmp/shim"
cat >"$tmp/shim/gitleaks" <<EOF
#!/bin/sh
printf '%s\n' "\$*" >>"$calls"
exit 0
EOF
chmod +x "$tmp/shim/gitleaks"

failed=0
fail() {
  printf 'FAIL %s: %s\n' "$1" "$2"
  printf '%s\n' "$out" | sed 's/^/       | /'
  failed=1
}
call_count() {
  if [ -f "$calls" ]; then
    wc -l <"$calls" | tr -d ' '
  else
    echo 0
  fi
}
# run_secrets <dir>: sets $out (stdout and stderr) and $status of `make secrets` in <dir>.
run_secrets() {
  rm -f "$calls"
  out=$(MAKEFLAGS= PATH="$tmp/shim:$PATH" "$make_cmd" --no-print-directory \
    -C "$1" -f "$makefile" secrets 2>&1)
  status=$?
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
  n=$(call_count)
  if [ "$status" -eq 0 ] || [ "$n" -ne 0 ]; then
    fail "shallow clone" "make secrets exited $status (expected non-zero) and called gitleaks $n times (expected never)"
  elif ! printf '%s\n' "$out" | grep -q 'this clone is shallow'; then
    fail "shallow clone" "the output does not say 'this clone is shallow'"
  else
    echo "ok   shallow clone: make secrets exited $status, said the clone is shallow, gitleaks not run"
  fi
fi

# 3. Not a repository. The ceiling stops git finding a repository in a parent directory.
norepo="$tmp/norepo"
mkdir "$norepo"
GIT_CEILING_DIRECTORIES=$tmp
export GIT_CEILING_DIRECTORIES
run_secrets "$norepo"
unset GIT_CEILING_DIRECTORIES
n=$(call_count)
if [ "$status" -eq 0 ] || [ "$n" -ne 0 ]; then
  fail "not a repository" "make secrets exited $status (expected non-zero) and called gitleaks $n times (expected never)"
elif ! printf '%s\n' "$out" | grep -q 'could not confirm a full git history'; then
  fail "not a repository" "the output does not say 'could not confirm a full git history'"
else
  echo "ok   not a repository: make secrets exited $status, could not confirm the history, gitleaks not run"
fi

if [ "$failed" -ne 0 ]; then
  echo "secrets-guard: fail"
  exit 1
fi
echo "secrets-guard: pass"
