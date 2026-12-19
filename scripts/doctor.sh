#!/bin/sh
# Check that the tools this repo needs are installed and at the right version.
# POSIX sh (macOS default). Prints one line per tool; exits 1 if anything is wrong.

REQUIRED_NODE_MAJOR=24
REQUIRED_PNPM_MAJOR=12
REQUIRED_PYTHON=3.12
# The uv version is not written here: its one source is the `required-version = "==X.Y.Z"`
# line of the root pyproject.toml ([tool.uv]), which must equal `version:` of setup-uv in
# .github/workflows/ci.yml. uv itself refuses to run at any other version.
UV_PIN=$(sed -n -E 's/^required-version[[:space:]]*=[[:space:]]*"([^"]*)".*$/\1/p' pyproject.toml 2>/dev/null | head -n 1)
UV_PIN_VERSION=
case "$UV_PIN" in
  ==*) printf '%s' "${UV_PIN#==}" | grep -Eq '^[0-9]+[.][0-9]+[.][0-9]+$' && UV_PIN_VERSION=${UV_PIN#==} ;;
esac
if [ -n "$UV_PIN_VERSION" ]; then
  UV_INSTALL="curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/$UV_PIN_VERSION/install.sh | sh"
else
  UV_INSTALL="see https://docs.astral.sh/uv/getting-started/installation/"
fi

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
  fail "uv not found. Install the pinned version: $UV_INSTALL  (not brew install uv: Homebrew installs the latest uv, which fails the pin)"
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
if [ -z "$UV_PIN_VERSION" ]; then
  fail "uv pin: pyproject.toml [tool.uv] needs an exact required-version = \"==X.Y.Z\" pin, equal to setup-uv's version: in .github/workflows/ci.yml; found ${UV_PIN:-no required-version line}"
fi
if have uv; then
  # `uv --version` does not check the pin, so it answers even when uv is the wrong version.
  uv_line=$(uv --version 2>/dev/null)
  uv_v=$(printf '%s\n' "$uv_line" | sed -n 's/^uv \([^ ]*\).*$/\1/p')
  uv_wrong=0
  if [ -z "$UV_PIN_VERSION" ]; then
    printf '  note  %-11s %s (not compared: no exact pin, see the FAIL line)\n' uv "${uv_line:-no version}"
  elif [ "$uv_v" = "$UV_PIN_VERSION" ]; then
    ok uv "$uv_v, matches the pin in pyproject.toml ($uv_line)"
  else
    uv_wrong=1
    fail "uv $UV_PIN_VERSION is required (the pin in pyproject.toml, same as CI), found ${uv_v:-nothing}. Fix: $UV_INSTALL (a Homebrew uv cannot be moved back to an older version: run brew uninstall uv first), or bump the pin in pyproject.toml and .github/workflows/ci.yml together, in a task"
  fi
  # A uv that does not meet the pin refuses every command that reads pyproject.toml,
  # uv python find included, so a Python FAIL would name the wrong cause. Without an exact pin
  # the doctor cannot tell whether uv meets it, so it skips the check then too.
  if [ "$uv_wrong" -ne 0 ]; then
    printf '  note  %-11s not checked: uv is not at the pinned version (see the uv FAIL line)\n' python
  elif [ -z "$UV_PIN_VERSION" ]; then
    printf '  note  %-11s not checked: no exact uv pin (see the uv pin FAIL line)\n' python
  else
    py=$(uv python find "$REQUIRED_PYTHON" 2>/dev/null)
    if [ -n "$py" ]; then
      ok python "$("$py" --version 2>&1) ($py)"
    else
      fail "Python $REQUIRED_PYTHON not found by uv. Install: uv python install $REQUIRED_PYTHON"
    fi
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

# 3c. The worker's own database login (T043, ADR-044): `make up` writes WORKER_DATABASE_URL into .env once
#     the role aibos_worker exists. Presence only (the value is never read out or printed). Never a
#     failure: a machine whose stack has not got T043's migration yet legitimately has none.
env_file=${ENV_FILE:-.env}
if [ -f "$env_file" ] && sed -n -E 's/^[[:space:]]*(export[[:space:]]+)?WORKER_DATABASE_URL=//p' "$env_file" | tr -d '\r' | grep -q .; then
  ok worker-login "WORKER_DATABASE_URL is set in $env_file (the job worker's own login)"
else
  printf '  note  %-11s WORKER_DATABASE_URL is not set in %s; run make up once the T043 migration is applied (the job worker cannot start without it)\n' worker-login "$env_file"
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
