#!/bin/sh
# Check that the tools this repo needs are installed and at the right version.
# POSIX sh (macOS default). Prints one line per tool; exits 1 if anything is wrong.

REQUIRED_NODE_MAJOR=24
REQUIRED_PNPM_MAJOR=12
REQUIRED_PYTHON=3.12

failed=0
fail() {
  printf '  FAIL  %s\n' "$1"
  failed=1
}
ok() {
  printf '  ok    %-11s %s\n' "$1" "$2"
}
have() {
  command -v "$1" >/dev/null 2>&1
}
major() {
  # "v24.22.3" -> "24"
  v=${1#v}
  printf '%s' "${v%%.*}"
}

# 1. Presence: name every missing tool, with an install hint.
missing=0
if ! have uv; then
  fail "uv not found. Install: brew install uv  (https://docs.astral.sh/uv/)"
  missing=1
fi
if ! have node; then
  fail "node not found. Install: nvm install $REQUIRED_NODE_MAJOR && nvm use $REQUIRED_NODE_MAJOR  (https://github.com/nvm-sh/nvm)"
  missing=1
fi
if ! have pnpm; then
  fail "pnpm not found. Install under Node $REQUIRED_NODE_MAJOR: npm i -g pnpm@$REQUIRED_PNPM_MAJOR"
  missing=1
fi
if ! have gitleaks; then
  fail "gitleaks not found. Install: brew install gitleaks"
  missing=1
fi

# 2. Versions, for the tools that are present.
if have uv; then
  ok uv "$(uv --version 2>/dev/null)"
  py=$(uv python find "$REQUIRED_PYTHON" 2>/dev/null)
  if [ -n "$py" ]; then
    ok python "$("$py" --version 2>&1) ($py)"
  else
    fail "Python $REQUIRED_PYTHON not found by uv. Install: uv python install $REQUIRED_PYTHON"
  fi
fi

if have node; then
  node_v=$(node --version 2>/dev/null)
  if [ "$(major "$node_v")" = "$REQUIRED_NODE_MAJOR" ]; then
    ok node "$node_v"
  else
    fail "Node $REQUIRED_NODE_MAJOR is required, found $node_v. Fix: nvm install $REQUIRED_NODE_MAJOR && nvm use $REQUIRED_NODE_MAJOR (this repo has an .nvmrc, so 'nvm use' is enough)"
  fi
fi

if have pnpm; then
  pnpm_v=$(pnpm --version 2>/dev/null)
  if [ "$(major "$pnpm_v")" = "$REQUIRED_PNPM_MAJOR" ]; then
    ok pnpm "$pnpm_v"
  else
    fail "pnpm $REQUIRED_PNPM_MAJOR.x is required, found ${pnpm_v:-nothing}. Fix: npm i -g pnpm@$REQUIRED_PNPM_MAJOR (installed per Node version, so run it under Node $REQUIRED_NODE_MAJOR)"
  fi
fi

if have gitleaks; then
  ok gitleaks "$(gitleaks version 2>/dev/null)"
fi

# 3. pre-commit comes from uv.lock, so it exists only after 'make setup'.
if [ -x .venv/bin/pre-commit ]; then
  ok pre-commit "$(.venv/bin/pre-commit --version 2>/dev/null)"
else
  printf '  note  %-11s not installed yet; run: make setup\n' pre-commit
fi

# 3b. Docker and the pinned Supabase CLI are needed by `make up`, not by `make verify` (yet), so
#     they never fail the doctor: a missing Docker is a WARN, a missing CLI a note.
if have docker; then
  docker_v=$(docker --version 2>/dev/null | sed -E 's/^Docker version ([^,]*),.*/\1/')
  # Bounded wait: a stuck Docker Desktop must not hang the doctor.
  docker info >/dev/null 2>&1 &
  docker_pid=$!
  waited=0
  while kill -0 "$docker_pid" 2>/dev/null && [ "$waited" -lt 80 ]; do
    sleep 0.1
    waited=$((waited + 1))
  done
  if kill -0 "$docker_pid" 2>/dev/null; then
    kill "$docker_pid" 2>/dev/null
    printf '  WARN  %-11s %s, but the daemon did not answer in 8 s; start Docker Desktop before make up\n' docker "${docker_v:-installed}"
  elif wait "$docker_pid"; then
    ok docker "${docker_v:-installed} (daemon answers)"
  else
    printf '  WARN  %-11s %s, but the daemon is not reachable; start Docker Desktop before make up\n' docker "${docker_v:-installed}"
  fi
else
  printf '  WARN  %-11s not found; make up needs Docker Desktop (https://www.docker.com/products/docker-desktop/)\n' docker
fi

if [ -x node_modules/.bin/supabase ]; then
  ok supabase "$(node_modules/.bin/supabase --version 2>/dev/null) (pinned in package.json)"
else
  printf '  note  %-11s not installed yet; run: make setup\n' supabase
fi

# 4. The commit-time half of the secret scan lives in .git/hooks/pre-commit. A warning, not a
#    failure: CI and fresh clones legitimately run verify without it.
hook=$(git rev-parse --git-path hooks/pre-commit 2>/dev/null)
if [ -n "$hook" ] && [ ! -x "$hook" ]; then
  printf '  WARN  %-11s git hook not installed, commits are not checked; run: make setup\n' pre-commit-hook
elif [ -n "$hook" ]; then
  ok pre-commit-hook "installed ($hook)"
fi

if [ "$failed" -ne 0 ]; then
  echo "doctor: problems found (see FAIL lines above)"
  exit 1
fi
echo "doctor: all required tools present"
