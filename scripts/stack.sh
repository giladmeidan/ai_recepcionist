#!/bin/sh
# Local Supabase stack: up | down | status.   POSIX sh (macOS default), no host psql or jq.
#
#   up      start the stack if it is not healthy, sync the four local values into .env, report health
#           (DATABASE_URL is the application role aibos_api, never the superuser; ADR-017).
#           First run: generates this machine's own secrets in ~/.config/aibos (T020), never the
#           CLI's built-in public defaults, and sets the aibos_api password once the running stack
#           is the hardened one. Also makes this machine's connection credentials key once (T303,
#           ADR-033) and writes it into .env. Once the role aibos_worker exists (T043, ADR-044) it also makes the
#           worker's login password once (its own file, mode 600), sets it, and writes WORKER_DATABASE_URL into
#           .env (never printed); with the role absent it says so in one note and changes nothing else.
#           When `db` is the only failing check it also removes the database's
#           JWT secret setting and supabase_admin's default grants, with no restart (T039).
#           It also starts our own S3 server for documents and writes its STORAGE_* settings into .env
#           (T378, scripts/storage.sh). A problem there never restarts or holds back Supabase.
#   down    stop this project's containers; the data volumes are kept
#   status  the health half of `up`: starts nothing, changes nothing
#
# Which stack (T391): scripts/stacks.txt names them. AIBOS_STACK in the environment (`make up STACK=second`) wins, then the
# AIBOS_STACK line `up` wrote into .env, then main. Another stack is the same config with its own project id, ports, secrets
# files and data: the CLI gets them through its own SUPABASE_* overrides, and supabase/config.jsonc is never edited.
#
# Every `supabase` call passes --agent no and explicit output flags, so an AI agent and a person
# see the same text (the CLI otherwise switches to JSON when it detects an agent).
# Output words: "ok" and "FAIL" per service, then one final line "STACK: up | down | unhealthy
# | fail". The word "pass" is reserved for `make verify`.

SUPA=node_modules/.bin/supabase
# The CLI reports usage to PostHog by default. The owner chose to keep that on (T002, 2026-11-28),
# so this script does not set DO_NOT_TRACK; set it in your own shell to opt out.
CONFIG=supabase/config.jsonc
ENV_FILE=${ENV_FILE:-.env}
# The login role the API connects as (created by the T006 migration, never by this script). Its
# password is per machine (AIBOS_API_DB_PASSWORD in the secrets file, T020), set by `up`.
# STACK_APP_ROLE exists so a test can point the script at a role that does not exist. It may only
# name aibos_api or aibos_api_<something>: never postgres or any other existing role, because the
# script sets this role's password and writes it into DATABASE_URL.
APP_ROLE=${STACK_APP_ROLE:-aibos_api}
# The worker's own login (T043, ADR-044; created by the T043 migration, never by this script). Same
# rule as above: STACK_WORKER_ROLE may only name aibos_worker or aibos_worker_<something>.
WORKER_ROLE=${STACK_WORKER_ROLE:-aibos_worker}
# Containers that must not be running: the services switched off in config.jsonc. PostgREST is
# checked by its own line (data api), Studio and pg_meta by WARN studio (a deliberate toggle).
FORBIDDEN='realtime|edge_runtime|edge-runtime|analytics|logflare|vector|pooler|supavisor|imgproxy'
DEMO_KID=b81269f1-21d8-4f2e-b719-c2240a840d90 # the CLI's built-in signing key (public, with its private part)
RESTART_MSG="restart it with make down && make up when nothing else is using it (the owner runs it, see docs/runbooks/local-stack.md)"

cmd=${1:-}
TMP=""
ENV_TMP=""
LOCK_DIR=""
cleanup() {
  [ -n "$ENV_TMP" ] && rm -f "$ENV_TMP"
  [ -n "$GEN_TMP" ] && rm -f "$GEN_TMP"
  [ -n "$LOCK_DIR" ] && rm -rf "$LOCK_DIR"
  [ -n "$TMP" ] && rm -rf "$TMP"
}
trap cleanup EXIT
trap 'printf "\nSTACK: fail - interrupted. Run make up again; if that fails, the owner runs make down and then make up.\n"; exit 130' INT TERM

usage() {
  echo "usage: sh scripts/stack.sh up|down|status" >&2
  exit 2
}
case "$cmd" in up | down | status) ;; *) usage ;; esac

PROJECT_ID=$(sed -n 's/^[[:space:]]*"project_id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CONFIG" 2>/dev/null | head -1)
if [ -z "$PROJECT_ID" ]; then
  echo "STACK: fail - could not read project_id from $CONFIG (run from the repo root)"
  exit 1
fi
case $PROJECT_ID in
  *[!A-Za-z0-9_-]*) echo "STACK: fail - project_id '$PROJECT_ID' in $CONFIG may only use letters, digits, _ and -"; exit 1 ;;
esac
# The stack this checkout uses (T391). A name that is not in the list stops everything: falling back to main could
# point a test, or a `down`, at the wrong database.
STACKS_FILE=scripts/stacks.txt
ENV_STACK=$([ -f "$ENV_FILE" ] && sed -n 's/^AIBOS_STACK=//p' "$ENV_FILE" | tr -d '\r' | grep -v '^$' | tail -1)
ENV_STACK=${ENV_STACK:-main} # the stack $ENV_FILE is for
STACK_NAME=${AIBOS_STACK:-$ENV_STACK}
STACK_LINE=$(awk -v n="$STACK_NAME" '$1 == n && NF == 3' "$STACKS_FILE" 2>/dev/null)
if [ -z "$STACK_LINE" ]; then
  echo "STACK: fail - there is no stack called '$STACK_NAME' in $STACKS_FILE (use main or second; AIBOS_STACK in $ENV_FILE)"
  exit 1
fi
STACK_OFFSET=${STACK_LINE##* }
if [ "$STACK_NAME" != main ]; then
  PROJECT_ID=$(echo "$STACK_LINE" | awk '{ print $2 }')
fi
DB_CONTAINER=supabase_db_$PROJECT_ID

# Ports come from the config (T002 R8), so a copy of the stack on other ports gets correct checks.
# cfg_port SECTION KEY: the first KEY of that top-level section (comments skipped).
cfg_port() {
  awk -v sec="$1" -v key="$2" '
    /^[ \t]*\/\// { next }
    /^  "[a-z_]+":[ \t]*\{/ { cur = $1; gsub(/[":]/, "", cur) }
    cur == sec && $0 ~ "^[ \t]*\"" key "\"[ \t]*:" { v = $0; sub(/^[^:]*:[ \t]*/, "", v); sub(/[^0-9].*$/, "", v); print v; exit }
  ' "$CONFIG"
}
PORT_API=$(cfg_port api port)
PORT_DB=$(cfg_port db port)
PORT_STUDIO=$(cfg_port studio port)
PORT_MAIL=$(cfg_port local_smtp port)
if [ -z "$PORT_API" ] || [ -z "$PORT_DB" ] || [ -z "$PORT_STUDIO" ] || [ -z "$PORT_MAIL" ]; then
  echo "STACK: fail - could not read the api, db, studio and local_smtp ports from $CONFIG"
  exit 1
fi
PORT_API=$((PORT_API + STACK_OFFSET))
PORT_DB=$((PORT_DB + STACK_OFFSET))
PORT_STUDIO=$((PORT_STUDIO + STACK_OFFSET))
PORT_MAIL=$((PORT_MAIL + STACK_OFFSET))
PORTS="$PORT_API:api $PORT_DB:postgres $PORT_MAIL:mailpit"

TMP=$(mktemp -d "${TMPDIR:-/tmp}/stack.XXXXXX") || exit 1

fail() {
  # fail "reason" ["what to do"]
  printf 'STACK: fail - %s\n' "$1"
  [ -n "${2:-}" ] && printf '  %s\n' "$2"
  exit 1
}

# Refuses any application role name other than aibos_api or aibos_api_<lower-case, digits, _>.
# Called before anything touches Docker or the database, so a wrong name can change nothing. The
# characters are listed (not a-z) so the check does not depend on the locale.
check_app_role_name() {
  case $APP_ROLE in
    aibos_api | aibos_api_*) ;;
    *) fail "the application role '$APP_ROLE' is not allowed: it must be aibos_api or start with aibos_api_." ;;
  esac
  case $APP_ROLE in
    *[!abcdefghijklmnopqrstuvwxyz0123456789_]*) fail "the application role '$APP_ROLE' may only use lower-case letters, digits and _." ;;
  esac
}

check_worker_role_name() {
  case $WORKER_ROLE in
    aibos_worker | aibos_worker_*) ;;
    *) fail "the worker role '$WORKER_ROLE' is not allowed: it must be aibos_worker or start with aibos_worker_." ;;
  esac
  case $WORKER_ROLE in
    *[!abcdefghijklmnopqrstuvwxyz0123456789_]*) fail "the worker role '$WORKER_ROLE' may only use lower-case letters, digits and _." ;;
  esac
}

# Replace key material in text from the CLI, so logs and evidence never hold a full key.
# The per-machine values are replaced as literals too (mask.sed, made by load_stack_env): they are
# hex or base64url, so no character in them means anything to sed.
mask() {
  if [ -f "$TMP/mask.sed" ]; then
    sed -E -f "$TMP/mask.sed" | sed -E 's/sb_(secret|publishable)_[A-Za-z0-9_-]+/sb_\1_.../g; s/eyJ[A-Za-z0-9_-]{10,}(\.[A-Za-z0-9_-]+)*/eyJ.../g'
  else
    sed -E 's/sb_(secret|publishable)_[A-Za-z0-9_-]+/sb_\1_.../g; s/eyJ[A-Za-z0-9_-]{10,}(\.[A-Za-z0-9_-]+)*/eyJ.../g'
  fi
}

# Progress of `supabase start` / `stop` without Docker's layer-by-layer noise, and without the
# summary box it prints at the end (it lists keys; the health report below replaces it).
cli_progress() {
  awk '
    { plain = $0; gsub(/\033\[[0-9;]*[A-Za-z]/, "", plain) }
    plain ~ /(Started|supabase) .*local development setup/ { done = 1 }
    done { next }
    /^[0-9a-f]{12}: / { next }
    /^(Digest|Status): / { next }
    /^[a-z0-9.\/-]+:[A-Za-z0-9._-]+$/ { next }
    { print; fflush() }
  ' | mask
}

# run_to SECONDS OUTFILE cmd args... : run with a time limit. Returns the command's status, or 124.
# Standard input is $RUN_IN (a file in $TMP, for SQL or a password) or /dev/null.
run_to() {
  _t=$1
  _o=$2
  shift 2
  "$@" <"${RUN_IN:-/dev/null}" >"$_o" 2>&1 &
  _p=$!
  _i=0
  _max=$((_t * 10))
  while kill -0 "$_p" 2>/dev/null; do
    if [ "$_i" -ge "$_max" ]; then
      kill "$_p" 2>/dev/null
      wait "$_p" 2>/dev/null
      return 124
    fi
    sleep 0.1
    _i=$((_i + 1))
  done
  wait "$_p"
}

sb() {
  "$SUPA" --agent no "$@"
}

# ---------------------------------------------------------------------------------------------
# Per-machine secrets (T020). They live outside every checkout, in $HOME/.config/aibos (mode 700),
# two files per project_id (mode 600, regular files): the env file with four values, and the
# signing key (a JSON array with one ES256 private JWK). Only `up` creates them. They reach the
# CLI through its environment (config.jsonc names them with env()), never a command line.
# AIBOS_SECRETS_DIR points the script at another directory (tests).

SECRETS_DIR=${AIBOS_SECRETS_DIR:-${HOME:+$HOME/.config/aibos}}
SEC_ENV=$SECRETS_DIR/stack-$PROJECT_ID.env
SEC_JWK=$SECRETS_DIR/stack-$PROJECT_ID-signing-keys.json
SEC_KEYS="AIBOS_STACK_JWT_SECRET AIBOS_STACK_PUBLISHABLE_KEY AIBOS_STACK_SECRET_KEY AIBOS_API_DB_PASSWORD"
GEN_TMP=""
SECRETS_OK=""

rand_hex() { od -An -v -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
rand_b64() { head -c 24 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n' | cut -c1-"$1"; }

sec_val() { [ -f "$SEC_ENV" ] && sed -n "s/^$1=//p" "$SEC_ENV" | head -1; }

# Prints a field (default: kid) of the one ES256 private key in the file; fails when the file is not
# that. The field `d` is the private part; it is read only to be masked.
jwk_kid() {
  node -e '
    const k = JSON.parse(require("fs").readFileSync(process.argv[1], "utf8"));
    if (!Array.isArray(k) || k.length !== 1 || k[0].alg !== "ES256" || !k[0].d || !k[0].kid) process.exit(1);
    console.log(k[0][process.argv[2] || "kid"]);
  ' "$1" "$2"
}

# Prints what is wrong with the secrets files (nothing when they are fine). Read-only.
secrets_problem() {
  [ -n "$SECRETS_DIR" ] || { echo "HOME is not set, so there is nowhere to keep the secrets"; return; }
  if [ -L "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is a symlink"; return; fi
  if [ -d "$SECRETS_DIR" ] && [ ! -O "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is not owned by you"; return; fi
  for _f in "$SEC_ENV" "$SEC_JWK"; do
    if [ -L "$_f" ]; then echo "$_f is a symlink"; return; fi
    if [ ! -e "$_f" ]; then echo "$_f is missing"; return; fi
    [ -f "$_f" ] || { echo "$_f is not a regular file"; return; }
  done
  for _k in $SEC_KEYS; do
    case $_k in
      AIBOS_STACK_PUBLISHABLE_KEY) _re='^sb_publishable_[A-Za-z0-9_-]{22}_[A-Za-z0-9_-]{8}$' ;;
      AIBOS_STACK_SECRET_KEY) _re='^sb_secret_[A-Za-z0-9_-]{22}_[A-Za-z0-9_-]{8}$' ;;
      *) _re='^[0-9a-f]{64}$' ;;
    esac
    _v=$(sec_val "$_k")
    if [ -z "$_v" ]; then echo "$SEC_ENV has no value for $_k"; return; fi
    printf '%s\n' "$_v" | grep -Eq "$_re" || { echo "$SEC_ENV has a malformed $_k"; return; }
  done
  jwk_kid "$SEC_JWK" >/dev/null 2>&1 || echo "$SEC_JWK is not a JSON array holding one ES256 private key"
}

# Modes: directory 700, files 600. `up` tightens them (and says so); `status` only warns.
secrets_loose() {
  [ "$(file_mode "$SECRETS_DIR")" = 700 ] || printf '%s ' "$SECRETS_DIR"
  for _f in "$SEC_ENV" "$SEC_JWK"; do
    [ -f "$_f" ] && [ "$(file_mode "$_f")" != 600 ] && printf '%s ' "$_f"
  done
}

# up only, under the lock. Creates what is missing; never touches a file that exists.
ensure_secrets() {
  [ -n "$SECRETS_DIR" ] || fail "HOME is not set, so there is nowhere to keep the secrets." "Set HOME and run: make up"
  for _t in od tr head base64 cut node; do
    command -v "$_t" >/dev/null 2>&1 || fail "'$_t' was not found on PATH; it is needed to generate this machine's secrets." "Install it, then run: make up"
  done
  if [ ! -d "$SECRETS_DIR" ]; then
    (umask 077 && mkdir -p "$SECRETS_DIR") || fail "could not create $SECRETS_DIR."
    echo "  note  created $SECRETS_DIR (mode 700)"
  fi
  if [ ! -e "$SEC_ENV" ] && [ ! -L "$SEC_ENV" ]; then
    GEN_TMP=$(umask 077 && mktemp "$SECRETS_DIR/.gen.XXXXXX") || fail "could not write in $SECRETS_DIR."
    {
      printf 'AIBOS_STACK_JWT_SECRET=%s\n' "$(rand_hex 32)"
      printf 'AIBOS_STACK_PUBLISHABLE_KEY=sb_publishable_%s_%s\n' "$(rand_b64 22)" "$(rand_b64 8)"
      printf 'AIBOS_STACK_SECRET_KEY=sb_secret_%s_%s\n' "$(rand_b64 22)" "$(rand_b64 8)"
      printf 'AIBOS_API_DB_PASSWORD=%s\n' "$(rand_hex 32)"
    } >"$GEN_TMP" && mv "$GEN_TMP" "$SEC_ENV" || fail "could not create $SEC_ENV."
    GEN_TMP=""
    echo "  note  created $SEC_ENV (mode 600)"
    [ -z "$(project_containers)" ] || echo "  note  a stack is running that was started with other values: $RESTART_MSG"
  fi
  if [ ! -e "$SEC_JWK" ] && [ ! -L "$SEC_JWK" ]; then
    # `gen signing-key` prints one JWK when the config it reads has no signing_keys_path, so it
    # runs in a scratch workdir (with the real config it would overwrite the file it points at).
    mkdir -p "$TMP/gen/supabase" && echo '{"project_id":"gen"}' >"$TMP/gen/supabase/config.jsonc"
    GEN_TMP=$(umask 077 && mktemp "$SECRETS_DIR/.gen.XXXXXX") || fail "could not write in $SECRETS_DIR."
    (umask 077 && "$SUPA" --agent no --workdir "$TMP/gen" gen signing-key --algorithm ES256 </dev/null >"$TMP/jwk" 2>/dev/null)
    { printf '['; tr -d '\n' <"$TMP/jwk"; printf ']\n'; } >"$GEN_TMP"
    # Checked before it is installed: a bad output must never become the file every later run trusts.
    jwk_kid "$GEN_TMP" >/dev/null 2>&1 || fail "supabase gen signing-key did not print one ES256 private key, so no signing key file was made." "Run: pnpm exec supabase --agent no gen signing-key --help, then make up again. Files made earlier in this run stay."
    mv "$GEN_TMP" "$SEC_JWK" || fail "could not create $SEC_JWK."
    GEN_TMP=""
    echo "  note  created $SEC_JWK (mode 600)"
  fi
  _p=$(secrets_problem)
  [ -z "$_p" ] || fail "$_p." "Restore the file from a backup, or delete both $SEC_ENV and $SEC_JWK to have make up make new ones (a running stack then needs the restart in docs/runbooks/local-stack.md). .env and the stack were not changed."
  _l=$(secrets_loose)
  if [ -n "$_l" ]; then
    chmod 700 "$SECRETS_DIR" && chmod 600 "$SEC_ENV" "$SEC_JWK" || fail "could not tighten the modes of $_l."
    echo "  note  tightened the modes of: $_l"
  fi
}

# ---------------------------------------------------------------------------------------------
# The connection credentials key (T303, ADR-033): the AES-256-GCM key that seals a connection's
# secrets (a Google refresh token) in the database. One line, CONNECTION_CREDENTIALS_KEY=<id>:<32
# bytes base64url> (a second, comma-separated entry is the previous key during a rotation). Its own
# file, so the T020 files and their strict checks are unchanged and a machine set up before T303
# gains a key with no reset. Only `up` creates it, once, and never rewrites it; it then writes the
# value into .env, so every worktree and both processes (API, worker) share it. Never printed.
SEC_CRED=$SECRETS_DIR/credentials-$PROJECT_ID.env
CRED_VAR=CONNECTION_CREDENTIALS_KEY
CRED_RE='^[A-Za-z0-9_-]{1,32}:[A-Za-z0-9_-]{43}=?(,[A-Za-z0-9_-]{1,32}:[A-Za-z0-9_-]{43}=?)?$'

# 32 random bytes in base64url, no padding: 43 characters.
rand_key() { head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'; }

cred_val() { [ -f "$SEC_CRED" ] && sed -n "s/^$CRED_VAR=//p" "$SEC_CRED" | head -1; }

# Prints what is wrong with the key file (nothing when it is fine). Read-only.
credentials_problem() {
  [ -n "$SECRETS_DIR" ] || { echo "HOME is not set, so there is nowhere to keep the key"; return; }
  if [ -L "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is a symlink"; return; fi
  if [ -d "$SECRETS_DIR" ] && [ ! -O "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is not owned by you"; return; fi
  if [ -L "$SEC_CRED" ]; then echo "$SEC_CRED is a symlink"; return; fi
  if [ ! -e "$SEC_CRED" ]; then echo "$SEC_CRED is missing"; return; fi
  [ -f "$SEC_CRED" ] || { echo "$SEC_CRED is not a regular file"; return; }
  [ -O "$SEC_CRED" ] || { echo "$SEC_CRED is not owned by you"; return; }
  _v=$(cred_val)
  if [ -z "$_v" ]; then echo "$SEC_CRED has no value for $CRED_VAR"; return; fi
  printf '%s\n' "$_v" | grep -Eq "$CRED_RE" || echo "$SEC_CRED has a malformed $CRED_VAR"
}

# up only, under the lock, after ensure_secrets (the directory exists). Creates the file when it is
# missing; never touches one that exists, except to tighten its mode.
ensure_credentials_key() {
  if [ ! -e "$SEC_CRED" ] && [ ! -L "$SEC_CRED" ]; then
    GEN_TMP=$(umask 077 && mktemp "$SECRETS_DIR/.gen.XXXXXX") || fail "could not write in $SECRETS_DIR."
    printf '%s=k%s:%s\n' "$CRED_VAR" "$(rand_hex 4)" "$(rand_key)" >"$GEN_TMP" && mv "$GEN_TMP" "$SEC_CRED" || fail "could not create $SEC_CRED."
    GEN_TMP=""
    echo "  note  created $SEC_CRED (mode 600)"
  fi
  _p=$(credentials_problem)
  [ -z "$_p" ] || fail "$_p." "Restore the file from a backup, or delete $SEC_CRED to have make up make a new key (every stored connection then needs reconnecting). .env and the stack were not changed."
  if [ "$(file_mode "$SEC_CRED")" != 600 ]; then
    chmod 600 "$SEC_CRED" || fail "could not tighten the mode of $SEC_CRED."
    echo "  note  tightened the mode of $SEC_CRED"
  fi
}

# The key into mask.sed, when the file is fine (base64url and ids: nothing in it means anything to
# sed). Never fails: a missing or bad file is the creds line's to report.
load_credentials_key() {
  CRED_OK=""
  [ -z "$(credentials_problem)" ] || return 0
  CRED_OK=1
  for _e in $(cred_val | tr ',' ' '); do printf 's/%s/.../g\n' "$_e"; done >>"$TMP/mask.sed"
}

# ---------------------------------------------------------------------------------------------
# The worker's login (T043, ADR-044 decision 3): the password of the role aibos_worker, made once per
# machine in its own file (ADR-033 decision 6's pattern: the T020 files and their checks stay as they
# are, and a machine set up before T043 gains the password with no reset). One line,
# AIBOS_WORKER_DB_PASSWORD=<64 hex>. Only `up` creates it, and only when the role exists in the database
# (so with the role absent nothing is made); it never rewrites it. `up` sets the role's password to it
# and writes WORKER_DATABASE_URL into .env, so the job worker (and the webhook listener) share it.
# Never printed.
SEC_WORKER=$SECRETS_DIR/worker-$PROJECT_ID.env
WORKER_PW_VAR=AIBOS_WORKER_DB_PASSWORD
WORKER_URL_VAR=WORKER_DATABASE_URL
WORKER_PW=""
WORKER_PRESENT=""

worker_val() { [ -f "$SEC_WORKER" ] && sed -n "s/^$WORKER_PW_VAR=//p" "$SEC_WORKER" | head -1; }

# Prints what is wrong with the password file (nothing when it is fine). Read-only.
worker_problem() {
  [ -n "$SECRETS_DIR" ] || { echo "HOME is not set, so there is nowhere to keep the password"; return; }
  if [ -L "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is a symlink"; return; fi
  if [ -d "$SECRETS_DIR" ] && [ ! -O "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is not owned by you"; return; fi
  if [ -L "$SEC_WORKER" ]; then echo "$SEC_WORKER is a symlink"; return; fi
  if [ ! -e "$SEC_WORKER" ]; then echo "$SEC_WORKER is missing"; return; fi
  [ -f "$SEC_WORKER" ] || { echo "$SEC_WORKER is not a regular file"; return; }
  [ -O "$SEC_WORKER" ] || { echo "$SEC_WORKER is not owned by you"; return; }
  _v=$(worker_val)
  if [ -z "$_v" ]; then echo "$SEC_WORKER has no value for $WORKER_PW_VAR"; return; fi
  printf '%s\n' "$_v" | grep -Eq '^[0-9a-f]{64}$' || echo "$SEC_WORKER has a malformed $WORKER_PW_VAR"
}

# up only, under the lock, once the role is known to exist. Creates the file when it is missing; never
# touches one that exists, except to tighten its mode. Puts the password into mask.sed.
ensure_worker_password() {
  if [ ! -e "$SEC_WORKER" ] && [ ! -L "$SEC_WORKER" ]; then
    GEN_TMP=$(umask 077 && mktemp "$SECRETS_DIR/.gen.XXXXXX") || fail "could not write in $SECRETS_DIR."
    printf '%s=%s\n' "$WORKER_PW_VAR" "$(rand_hex 32)" >"$GEN_TMP" && mv "$GEN_TMP" "$SEC_WORKER" || fail "could not create $SEC_WORKER."
    GEN_TMP=""
    echo "  note  created $SEC_WORKER (mode 600)"
  fi
  _p=$(worker_problem)
  [ -z "$_p" ] || fail "$_p." "Restore the file from a backup, or delete $SEC_WORKER to have make up make a new password (it is set again on the role). $ENV_FILE was not changed."
  if [ "$(file_mode "$SEC_WORKER")" != 600 ]; then
    chmod 600 "$SEC_WORKER" || fail "could not tighten the mode of $SEC_WORKER."
    echo "  note  tightened the mode of $SEC_WORKER"
  fi
  WORKER_PW=$(worker_val)
  printf 's/%s/.../g\n' "$WORKER_PW" >>"$TMP/mask.sed"
}

# Puts the per-machine values into the environment of every `supabase` call below (config.jsonc
# reads them with env()), and the literal values into mask.sed. When the files are missing or
# bad, placeholders keep `down` and `status` working (an unset env() makes every CLI command
# fail); the secrets line then reports the problem and no key is used for a check.
load_stack_env() {
  load_stack_overrides
  _p=$(secrets_problem)
  if [ -z "$_p" ]; then
    SECRETS_OK=1
    for _k in AIBOS_STACK_JWT_SECRET AIBOS_STACK_PUBLISHABLE_KEY AIBOS_STACK_SECRET_KEY; do
      export "$_k=$(sec_val "$_k")"
    done
    export AIBOS_STACK_SIGNING_KEYS_PATH=$SEC_JWK
    API_PW=$(sec_val AIBOS_API_DB_PASSWORD)
    FILE_KID=$(jwk_kid "$SEC_JWK")
    { for _k in $SEC_KEYS; do printf 's/%s/.../g\n' "$(sec_val "$_k")"; done; printf 's/%s/.../g\n' "$(jwk_kid "$SEC_JWK" d)"; } >"$TMP/mask.sed"
  else
    SECRETS_PROBLEM=$_p
    echo '[]' >"$TMP/no-keys.json"
    # Valid in shape (the CLI checks length), worth nothing: they are never used for a check.
    export AIBOS_STACK_JWT_SECRET=placeholder-placeholder-placeholder
    export AIBOS_STACK_PUBLISHABLE_KEY=sb_publishable_placeholderplaceholde_placehol
    export AIBOS_STACK_SECRET_KEY=sb_secret_placeholderplaceholde_placehol
    export AIBOS_STACK_SIGNING_KEYS_PATH=$TMP/no-keys.json
  fi
  load_google_env
  load_credentials_key
  # The worker's password, when its file is fine (hex: nothing in it means anything to sed). Never fails.
  [ -n "$(worker_problem)" ] || printf 's/%s/.../g\n' "$(worker_val)" >>"$TMP/mask.sed"
}

# The CLI's own overrides for a stack other than main (T391): the prefix SUPABASE_ and the config path (G4 in
# docs/references/supabase-local.md). On main nothing is set, so the CLI reads the config alone, as before; but a checkout
# that comes back from another stack still has that stack's lines in supabase/.env.local, which the CLI reads, so there main's own
# values are set over them until `up` has taken the lines out.
STACK_VARS="SUPABASE_PROJECT_ID SUPABASE_API_PORT SUPABASE_DB_PORT SUPABASE_DB_SHADOW_PORT SUPABASE_DB_POOLER_PORT SUPABASE_STUDIO_PORT SUPABASE_LOCAL_SMTP_PORT SUPABASE_LOCAL_SMTP_SMTP_PORT"
load_stack_overrides() {
  unset $STACK_VARS
  if [ "$STACK_NAME" = main ] && ! grep -q '^SUPABASE_PROJECT_ID=' supabase/.env.local 2>/dev/null; then return 0; fi
  export SUPABASE_PROJECT_ID=$PROJECT_ID
  export SUPABASE_API_PORT=$PORT_API
  export SUPABASE_DB_PORT=$PORT_DB
  export SUPABASE_DB_SHADOW_PORT=$(($(cfg_port db shadow_port) + STACK_OFFSET))
  export SUPABASE_DB_POOLER_PORT=$((54329 + STACK_OFFSET))
  export SUPABASE_STUDIO_PORT=$PORT_STUDIO
  export SUPABASE_LOCAL_SMTP_PORT=$PORT_MAIL
  export SUPABASE_LOCAL_SMTP_SMTP_PORT=$(($(cfg_port local_smtp smtp_port) + STACK_OFFSET))
}

# Google sign-in (T215, ADR-028). The owner's Google client id and secret sit in the root .env under
# the two names below (the shell's own environment wins). They reach the CLI's environment for
# config.jsonc's env(), and the CLI's own override SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED is set to
# true only when both are present and well formed, because `enabled` itself cannot read env() and
# with `true` and no value Auth would offer Google with the literal text env(...) as client id
# (docs/references/supabase-local.md, G1 to G4). Never fails: an absent, half-set or malformed pair
# means Google off, with both variables still defined (empty), so every CLI command works. The
# values are never printed; they go into mask.sed and into supabase/.env.local (write_cli_env).
GOOGLE_ID_VAR=SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID
GOOGLE_SECRET_VAR=SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET
GOOGLE_ID=""
GOOGLE_SECRET=""
GOOGLE_ON=false
GOOGLE_NOTE=""

# env_file_val NAME: the value of NAME= in $ENV_FILE ("export " and one pair of quotes allowed).
# The last NON-EMPTY definition wins: `.env.example`'s empty `NAME=` line, copied into `.env`, must
# not hide a value the owner adds below it (nor one above it, if they leave the empty line last).
env_file_val() {
  [ -f "$ENV_FILE" ] || return 0
  sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?$1=//p" "$ENV_FILE" | tr -d '\r' |
    sed -E "s/^\"(.*)\"\$/\1/; s/^'(.*)'\$/\1/" | grep -v '^$' | tail -1
}

load_google_env() {
  _id=${SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID:-$(env_file_val "$GOOGLE_ID_VAR")}
  _sec=${SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET:-$(env_file_val "$GOOGLE_SECRET_VAR")}
  GOOGLE_ID=""
  GOOGLE_SECRET=""
  GOOGLE_ON=false
  GOOGLE_NOTE=""
  if [ -z "$_id" ] && [ -z "$_sec" ]; then
    GOOGLE_NOTE="no client id and secret in $ENV_FILE"
  elif [ -z "$_id" ] || [ -z "$_sec" ]; then
    GOOGLE_NOTE="only one of $GOOGLE_ID_VAR and $GOOGLE_SECRET_VAR is set in $ENV_FILE"
  elif printf '%s%s' "$_id" "$_sec" | grep -q '[^A-Za-z0-9._-]'; then
    GOOGLE_NOTE="a Google value in $ENV_FILE has a character other than letters, digits, . _ - (copy it again without spaces or quotes)"
  else
    GOOGLE_ID=$_id
    GOOGLE_SECRET=$_sec
    GOOGLE_ON=true
    printf 's/%s/.../g\ns/%s/.../g\n' "$GOOGLE_SECRET" "$GOOGLE_ID" >>"$TMP/mask.sed"
  fi
  export SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID=$GOOGLE_ID
  export SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET=$GOOGLE_SECRET
  export SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED=$GOOGLE_ON
}

# The S3 server for documents (T378): storage_up, storage_line, storage_write_env, storage_down.
. "$(dirname "$0")/storage.sh"

# ---------------------------------------------------------------------------------------------
# Preflight

require_docker() {
  # $1: what to run once Docker is back
  if ! command -v docker >/dev/null 2>&1; then
    fail "docker was not found on PATH." "Install Docker Desktop (https://www.docker.com/products/docker-desktop/), start it, then run: make $1"
  fi
  if ! run_to 8 "$TMP/docker-info" docker info; then
    if [ "$1" = down ]; then
      fail "could not reach Docker, so I cannot tell whether the stack is running." "Start Docker Desktop, wait until it says it is running, then run: make down"
    fi
    fail "Docker is not running or not reachable." "Start Docker Desktop, wait until it says it is running, then run: make $1"
  fi
}

require_cli() {
  if [ ! -x "$SUPA" ]; then
    fail "the pinned Supabase CLI is not installed." "Run: make setup"
  fi
}

# One `up` or `down` at a time per project_id (clones and worktrees share one stack). A second
# caller waits for the first and then sees a healthy stack instead of restarting it.
# The lock is a directory in a per-user place ($HOME/.cache/aibos, mode 700), not in a shared /tmp.

# True when the process exists. A process we may not signal (EPERM) still exists.
pid_alive() {
  _e=$(kill -0 "$1" 2>&1) && return 0
  case $_e in *ermitted* | *EPERM*) return 0 ;; esac
  return 1
}

# Removes a dead owner's lock. Returns 0 when the lock is gone or someone else removed it first.
# The lock is renamed first (atomic, so only one caller wins) and only deleted if it still holds
# the dead pid we saw.
reap_stale_lock() {
  _l=$1
  _dead=$2
  _s="$_l.stale.$$"
  if ! mv "$_l" "$_s" 2>/dev/null; then
    [ -d "$_l" ] && return 1 # still there and we could not move it
    return 0
  fi
  if [ "$(cat "$_s/pid" 2>/dev/null)" != "$_dead" ]; then
    mv "$_s" "$_l" 2>/dev/null # we moved a lock that a live process had just taken; put it back
    return 0
  fi
  rm -rf "$_s" 2>/dev/null || printf 'note: could not delete %s; you can remove it.\n' "$_s"
  return 0
}

take_lock() {
  [ -n "${HOME:-}" ] || fail "HOME is not set, so there is nowhere to keep the lock." "Set HOME and run: make $cmd"
  _dir="$HOME/.cache/aibos"
  (umask 077 && mkdir -p "$_dir") 2>/dev/null && chmod 700 "$_dir" 2>/dev/null || fail "could not create the lock folder $_dir." "Check its permissions, then run: make $cmd"
  _lock="$_dir/stack-$PROJECT_ID.lock"
  _waited=0
  _told=""
  while ! (umask 077 && mkdir "$_lock") 2>/dev/null; do
    if [ ! -d "$_lock" ]; then
      fail "could not create the lock $_lock." "Check the permissions of $_dir, then run: make $cmd"
    fi
    _pid=$(cat "$_lock/pid" 2>/dev/null)
    if [ -n "$_pid" ] && ! pid_alive "$_pid"; then
      reap_stale_lock "$_lock" "$_pid" || fail "the lock $_lock belongs to a dead process (pid $_pid) and could not be removed." "Remove it by hand (rm -rf $_lock), then run: make $cmd"
    else
      if [ -z "$_told" ]; then
        echo "Another make up or make down for this project is running (lock $_lock); waiting for it to finish."
        _told=1
      fi
      sleep 0.5
    fi
    _waited=$((_waited + 1))
    if [ "$_waited" -ge 1800 ]; then
      fail "waited 15 minutes for the lock $_lock." "If no other make up or make down is running, remove it (rm -rf $_lock), then run: make $cmd"
    fi
  done
  echo $$ >"$_lock/pid"
  LOCK_DIR=$_lock
}

# Names of this project's containers that exist but are not running (exited or created).
stopped_containers() {
  project_containers | sort >"$TMP/running.list"
  project_containers -a | sort | comm -23 - "$TMP/running.list"
}

# Names of this project's containers. $1 = "-a" to include stopped ones.
project_containers() {
  docker ps $1 --format '{{.Names}}' 2>/dev/null | grep -E "^supabase_.*_${PROJECT_ID}\$"
}

check_ports() {
  command -v lsof >/dev/null 2>&1 || return 0
  for entry in $PORTS; do
    port=${entry%%:*}
    name=${entry#*:}
    holder=$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | awk 'NR==2 { print $1 " (pid " $2 ")" }')
    if [ -n "$holder" ]; then
      pid=$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | awk 'NR==2 { print $2 }')
      fail "port $port ($name) is already in use by $holder." "Free it (for example: kill $pid, or stop that program), then run: make up. Ports used: $(echo "$PORTS" | tr ' ' '\n' | cut -d: -f1 | tr '\n' ' ')."
    fi
  done
}

# ---------------------------------------------------------------------------------------------
# Status values and health checks

# Reads `supabase status -o env` into $TMP/status.env. Returns non-zero when the CLI cannot.
# `status` waits on the CLI's project lock while another start is running, so it gets a time
# limit; on a timeout the report carries on with the keys from .env (see health_report).
read_status() {
  run_to 12 "$TMP/status.env" "$SUPA" --agent no status -o env
  _rc=$?
  if [ "$_rc" -eq 124 ]; then
    STATUS_NOTE="supabase status did not answer in 12 s (another CLI command running?); using keys from $ENV_FILE"
  fi
  return "$_rc"
}

sval() {
  sed -n -E 's/^'"$1"'="?(.*[^"])"?$/\1/p' "$TMP/status.env" | head -1
}

# curl_code URL [apikey] -> prints the HTTP status ("000" when nothing answers)
curl_code() {
  if [ -n "${2:-}" ]; then
    printf 'header = "apikey: %s"\n' "$2" | curl -s -o "$TMP/body" -w '%{http_code}' --max-time 5 -K - "$1" 2>/dev/null
  else
    curl -s -o "$TMP/body" -w '%{http_code}' --max-time 5 "$1" 2>/dev/null
  fi
}

UNHEALTHY=""
HARDEN_RAN=""
DB_UNFIXABLE=""
STATUS_NOTE=""
line_ok() { printf '  ok    %-9s %-46s %s\n' "$1" "$2" "$3"; }
line_fail() {
  printf '  FAIL  %-9s %-46s %s\n' "$1" "$2" "$3"
  UNHEALTHY="${UNHEALTHY:+$UNHEALTHY, }$1"
}

# expect_http NAME URL APIKEY "ok codes (space separated)" DETAIL
expect_http() {
  code=$(curl_code "$2" "$3")
  case " $4 " in
    *" $code "*) line_ok "$1" "$2" "$5 (HTTP $code)" ;;
    *) line_fail "$1" "$2" "HTTP $code, expected $4" ;;
  esac
}

# Postgres handshake on the host port DATABASE_URL uses (an SSLRequest; a live server answers S or N).
# Returns 0 when it answers, 1 when it does not, 2 when the probe could not run (no nc).
host_postgres_answers() {
  command -v nc >/dev/null 2>&1 || return 2
  _a=$(printf '\000\000\000\010\004\322\026\057' | nc -w 2 127.0.0.1 "$PORT_DB" 2>/dev/null | head -c 1)
  [ "$_a" = S ] || [ "$_a" = N ]
}

# Reads `docker ps --format '{{.Names}} {{.Ports}}'` lines on stdin and prints the host ports that
# are published on any address other than 127.0.0.1 or [::1] (0.0.0.0, [::], :::, a LAN address).
exposed_ports_filter() {
  grep -E "^supabase_.*_${PROJECT_ID} " | sed -E 's/^[^ ]+ //' | tr ',' '\n' |
    sed -n -E 's/^ *(.*):([0-9]+(-[0-9]+)?)->.*/\1 \2/p' |
    awk '$1 != "127.0.0.1" && $1 != "[::1]" { print $2 }' | sort -u | tr '\n' ' '
}

exposed_ports() {
  docker ps --format '{{.Names}} {{.Ports}}' 2>/dev/null | exposed_ports_filter
}

# Of the containers named (db, kong, auth, ...), prints the ones that are not running.
missing_containers() {
  for c in "$@"; do
    grep -qx "supabase_${c}_${PROJECT_ID}" "$TMP/running" || printf 'supabase_%s_%s ' "$c" "$PROJECT_ID"
  done
}

# The kids in the JWKS body of the running Auth ($TMP/body).
jwks_kids() { grep -o '"kid":"[^"]*"' "$TMP/body" | sed 's/"kid":"\(.*\)"/\1/' | tr '\n' ' '; }

# SQL of the `db` line (run as postgres over the container's socket, SQL on stdin). Three counts,
# never a value: "<settings holding app.settings.jwt_secret, any role or database>|<supabase_admin
# default grants in public to anon, authenticated or service_role>|<those settings that harden_db
# cannot remove: not the setting of database postgres for every role>" (T039).
DB_CHECK_SQL="select (select count(*) from pg_db_role_setting, unnest(setconfig) c where c like 'app.settings.jwt_secret=%') || '|' || (select count(*) from pg_default_acl d, aclexplode(d.defaclacl) a where d.defaclrole = 'supabase_admin'::regrole and d.defaclnamespace = 'public'::regnamespace and a.grantee in (select oid from pg_roles where rolname in ('anon', 'authenticated', 'service_role'))) || '|' || (select count(*) from pg_db_role_setting s, unnest(s.setconfig) c where c like 'app.settings.jwt_secret=%' and not (s.setrole = 0 and s.setdatabase = (select oid from pg_database where datname = 'postgres')))"

health_report() {
  UNHEALTHY=""
  DB_UNFIXABLE=""
  docker ps --format '{{.Names}}' >"$TMP/running" 2>/dev/null
  STATUS_NOTE=""
  read_status
  [ -n "$STATUS_NOTE" ] && printf '  note  %s\n' "$STATUS_NOTE"
  api=$(sval API_URL)
  api=${api:-http://127.0.0.1:$PORT_API}
  # The keys are this machine's own (the CLI's status prints what the config says, not what runs).
  pub=""
  sec=""
  if [ -n "$SECRETS_OK" ]; then
    pub=$(sec_val AIBOS_STACK_PUBLISHABLE_KEY)
    sec=$(sec_val AIBOS_STACK_SECRET_KEY)
  fi

  if [ -n "$SECRETS_OK" ]; then
    _loose=$(secrets_loose)
    line_ok secrets "$SECRETS_DIR" "per-machine files present${_loose:+; WARN modes too loose on: $_loose(make up tightens them)}"
  else
    line_fail secrets "$SECRETS_DIR" "${SECRETS_PROBLEM:-not readable}: run make up"
  fi

  # The connection credentials key (T303): a WARN, never an unhealthy stack. Without it the stack
  # works; only connecting a calendar is "not set up on this machine".
  if [ -n "$CRED_OK" ]; then
    if [ "$(env_file_val "$CRED_VAR")" = "$(cred_val)" ]; then
      line_ok creds "$SEC_CRED" "connection credentials key present, the same in $ENV_FILE (not printed)"
    else
      printf '  WARN  %-9s %-46s %s\n' creds "$SEC_CRED" "$ENV_FILE does not hold this machine's key yet: run make up"
    fi
  else
    printf '  WARN  %-9s %-46s %s\n' creds "$SEC_CRED" "$(credentials_problem): run make up (connecting a calendar is off until then)"
  fi

  # The worker's login (T043): a WARN, never an unhealthy stack. Before T043's migration there is no role,
  # so no password and no line in .env; the job worker is what is "not set up on this machine".
  _wp=$(worker_problem)
  if [ -n "$_wp" ]; then
    if [ -e "$SEC_WORKER" ] || [ -L "$SEC_WORKER" ]; then _wp="a problem: $_wp"; else _wp="not made yet"; fi
    printf '  WARN  %-9s %-46s %s\n' worker "$SEC_WORKER" "worker login password $_wp: run make up once T043's migration is applied (the job worker cannot start without it)"
  else
    case $(env_file_val "$WORKER_URL_VAR") in
      *"://$WORKER_ROLE:$(worker_val)@"*) line_ok worker "$SEC_WORKER" "worker login password present, $WORKER_URL_VAR in $ENV_FILE uses it (not printed)" ;;
      *) printf '  WARN  %-9s %-46s %s\n' worker "$SEC_WORKER" "$ENV_FILE has no $WORKER_URL_VAR for this machine's password yet: run make up" ;;
    esac
  fi

  m=$(missing_containers db)
  if [ -n "$m" ]; then
    line_fail postgres "127.0.0.1:$PORT_DB" "container ${m}is not running"
  elif run_to 10 "$TMP/pg" docker exec "$DB_CONTAINER" psql -U postgres -d postgres -tAc 'show server_version'; then
    # The query ran inside the container. DATABASE_URL uses the host port, so also speak the
    # Postgres protocol to it (an SSLRequest; a live server answers S or N).
    host_postgres_answers
    case $? in
      0) line_ok postgres "127.0.0.1:$PORT_DB" "PostgreSQL $(tr -d ' \n' <"$TMP/pg"), host port answers" ;;
      2)
        line_ok postgres "127.0.0.1:$PORT_DB" "PostgreSQL $(tr -d ' \n' <"$TMP/pg") (query inside the container)"
        printf '  note  postgres host port %s was not checked (nc not found)\n' "$PORT_DB"
        ;;
      *) line_fail postgres "127.0.0.1:$PORT_DB" "query works inside the container but host port $PORT_DB does not answer" ;;
    esac
  else
    line_fail postgres "127.0.0.1:$PORT_DB" "query through docker exec failed"
  fi

  # Data API (PostgREST) is off: no container, and the gateway does not answer 200.
  if project_containers | grep -q "^supabase_rest_${PROJECT_ID}\$"; then
    line_fail "data api" "$api/rest/v1/" "PostgREST is running (old config); $RESTART_MSG"
  else
    _c=$(curl_code "$api/rest/v1/" "$pub")
    if [ "$_c" = 200 ]; then
      line_fail "data api" "$api/rest/v1/" "answers 200 with no PostgREST container (old config); $RESTART_MSG"
    else
      line_ok "data api" "$api/rest/v1/" "off: no PostgREST container (gateway HTTP $_c)"
    fi
  fi

  m=$(missing_containers auth)
  if [ -n "$m" ]; then
    line_fail auth "$api/auth/v1/health" "container ${m}is not running"
  elif [ -z "$pub" ]; then
    line_fail auth "$api/auth/v1/health" "no publishable key to test with (run make up)"
  else
    expect_http auth "$api/auth/v1/health" "$pub" "200" "GoTrue health"
  fi

  # Auth signs with exactly the per-machine key. The CLI's built-in key is public.
  if [ -z "$m" ] && [ -n "$FILE_KID" ]; then
    curl_code "$api/auth/v1/.well-known/jwks.json" >/dev/null
    _kids=$(jwks_kids)
    if [ "$_kids" = "$FILE_KID " ] && [ "$(grep -o '"alg":"[^"]*"' "$TMP/body" | tr -d '\n')" = '"alg":"ES256"' ]; then
      line_ok keys "$api/auth/v1/.well-known/jwks.json" "one ES256 key, the per-machine one"
    else
      case $_kids in
        *"$DEMO_KID"*) line_fail keys "$api/auth/v1/.well-known/jwks.json" "the CLI's public demo key is still trusted (old config); $RESTART_MSG" ;;
        *) line_fail keys "$api/auth/v1/.well-known/jwks.json" "keys [${_kids:-none}] are not exactly the per-machine key (old config); $RESTART_MSG" ;;
      esac
    fi
  else
    line_fail keys "$api/auth/v1/.well-known/jwks.json" "cannot check without the secrets files or Auth: run make up first; if the stack still runs the old config, $RESTART_MSG"
  fi

  # Google sign-in (T215): what Auth says against what .env asks for. Auth reads the two values only
  # when it starts, so a difference is a WARN with the restart advice, never a failed stack.
  if [ -z "$(missing_containers auth)" ] && [ "$(curl_code "$api/auth/v1/settings" "$pub")" = 200 ]; then
    _g=$(grep -o '"google":[a-z]*' "$TMP/body" | head -1 | sed 's/.*://')
    if [ "$_g" = true ] && [ "$GOOGLE_ON" = true ]; then
      line_ok google "$api/auth/v1/settings" "on (client id and secret from $ENV_FILE, not printed)"
    elif [ "$_g" = false ] && [ "$GOOGLE_ON" = false ]; then
      line_ok google "$api/auth/v1/settings" "off ($GOOGLE_NOTE)"
    elif [ "$GOOGLE_ON" = true ]; then
      printf '  WARN  %-9s %-46s %s\n' google "$api/auth/v1/settings" "$ENV_FILE has the Google values but Auth runs with Google off; $RESTART_MSG"
    else
      printf '  WARN  %-9s %-46s %s\n' google "$api/auth/v1/settings" "Auth runs with Google on but $GOOGLE_NOTE; $RESTART_MSG"
    fi
  fi

  m=$(missing_containers storage)
  if [ -n "$m" ]; then
    line_fail storage "$api/storage/v1/bucket" "container ${m}is not running"
  elif [ -z "$sec" ]; then
    line_fail storage "$api/storage/v1/bucket" "no secret key to test with (run make up)"
  else
    expect_http storage "$api/storage/v1/bucket" "$sec" "200" "bucket list with the secret key"
  fi

  m=$(missing_containers inbucket)
  if [ -n "$m" ]; then
    line_fail mailpit "http://127.0.0.1:$PORT_MAIL/api/v1/info" "container ${m}is not running"
  else
    expect_http mailpit "http://127.0.0.1:$PORT_MAIL/api/v1/info" "" "200" "mail catcher"
  fi

  # Our S3 server (T378). Its own flag, not UNHEALTHY: it never decides what happens to Supabase.
  storage_line

  # Database hardening that `up` applies (harden_db); `status` only reports it.
  if [ -z "$(missing_containers db)" ]; then
    RUN_IN=$TMP/db-check.sql
    echo "$DB_CHECK_SQL;" >"$RUN_IN"
    _w="app.settings.jwt_secret, supabase_admin defaults"
    if run_to 10 "$TMP/dbchk" docker exec -i "$DB_CONTAINER" psql -U postgres -d postgres -X -tA; then
      _n=$(tr -d ' \n' <"$TMP/dbchk")
      case $_n in
        0\|0\|0) line_ok db "$_w" "no JWT secret setting, no default grants to anon, authenticated, service_role" ;;
        [0-9]*\|[0-9]*\|[0-9]*)
          _what=""
          [ "${_n%%|*}" = 0 ] || _what="the JWT secret setting (app.settings.jwt_secret) is there"
          _rest=${_n#*|}
          [ "${_rest%%|*}" = 0 ] || _what="${_what:+$_what; }supabase_admin's default grants to anon, authenticated, service_role are there"
          if [ "${_rest##*|}" = 0 ]; then
            line_fail db "$_w" "$_what; make up fixes this, no restart"
          else
            DB_UNFIXABLE=1
            line_fail db "$_w" "$_what; a copy outside database postgres or for one role is there: make up cannot remove it, see docs/runbooks/local-stack.md"
          fi ;;
        *) line_fail db "$_w" "the check query failed" ;;
      esac
    else
      line_fail db "$_w" "the check query failed"
    fi
    RUN_IN=""
  fi

  extra=$(project_containers | grep -E "^supabase_($FORBIDDEN)_")
  # Storage's S3 endpoint has keys that are constants of the CLI (public): it must be off (S1).
  if docker inspect "supabase_storage_$PROJECT_ID" --format '{{range .Config.Env}}{{println .}}{{end}}' 2>/dev/null | grep -q '^S3_PROTOCOL_ENABLED=true'; then
    extra="$extra S3-protocol (storage, keys are the CLI's public constants)"
  fi
  if [ -n "$extra" ]; then
    line_fail config "supabase/config.jsonc" "services that should be off are running: $(echo "$extra" | tr '\n' ' '); $RESTART_MSG"
  else
    printf '  ok    %-9s %-46s %s\n' off "supabase/config.jsonc" "realtime, edge runtime, analytics, pooler, S3 protocol not running"
  fi
  if project_containers | grep -qE "^supabase_(studio|pg_meta)_${PROJECT_ID}\$"; then
    printf '  WARN  %-9s %-46s %s\n' studio "http://127.0.0.1:$PORT_STUDIO/" "unauthenticated SQL on port $PORT_STUDIO; turn it off when done, see docs/runbooks/local-stack.md"
  fi
  exposed=$(exposed_ports)
  if [ -n "$exposed" ]; then
    printf '  WARN  %-9s %-46s %s\n' exposed "ports $exposed" "are published beyond this computer (0.0.0.0 or another non-loopback address); see README: Local network exposure"
  fi
  [ -z "$UNHEALTHY" ]
}

# ---------------------------------------------------------------------------------------------
# .env sync: writes only the four Supabase lines, leaves every other byte alone. A replaced line
# keeps its "export " prefix and its CRLF ending; a line appended because the key was missing
# ends in a plain newline.

file_mode() {
  if [ "$(uname)" = Darwin ]; then stat -f %Lp "$1"; else stat -c %a "$1"; fi
}

SYNC_KEYS="SUPABASE_URL SUPABASE_PUBLISHABLE_KEY SUPABASE_SECRET_KEY DATABASE_URL"

# Sets the per-machine password of the application role, idempotently, and fails (STACK: fail,
# .env untouched) when the role is missing. It never applies a migration itself: worktrees on different
# branches share one database, so an auto-apply could push an unmerged migration into it. It never
# falls back to the superuser URL either.
ensure_app_role() {
  check_app_role_name
  # One row per login role of that name: "t" when it is a superuser or bypasses RLS, else "f".
  if ! run_to 10 "$TMP/role" docker exec "$DB_CONTAINER" psql -U postgres -d postgres -tAc "select rolsuper or rolbypassrls from pg_roles where rolname = '$APP_ROLE' and rolcanlogin"; then
    fail "could not look up the application role $APP_ROLE in the database." "$ENV_FILE was not changed."
  fi
  case $(tr -d ' \n' <"$TMP/role") in
    f) ;;
    t) fail "the application role $APP_ROLE is a superuser or bypasses Row-Level Security, so I will not use it. $ENV_FILE was not changed." ;;
    *) fail "the application role $APP_ROLE does not exist yet, so $ENV_FILE was not changed. Apply the migrations, then run make up. Run: pnpm exec supabase migration up" ;;
  esac
  # psql's \password takes the new password on stdin and sends only its SCRAM verifier, so the
  # clear text is in neither the server log, pg_stat_statements nor any argv (S8). The stdin file
  # is in $TMP (mode 700) and is deleted with it.
  RUN_IN=$TMP/app-password.in
  printf '\\password %s\n%s\n%s\n' "$APP_ROLE" "$API_PW" "$API_PW" >"$RUN_IN"
  run_to 10 "$TMP/role" docker exec -i "$DB_CONTAINER" psql -U postgres -d postgres -X -q -v ON_ERROR_STOP=1
  _rc=$?
  RUN_IN=""
  rm -f "$TMP/app-password.in"
  if [ "$_rc" -ne 0 ]; then
    fail "could not set the password of the application role $APP_ROLE." "$ENV_FILE was not changed."
  fi
}

# The worker's login (T043): sets its per-machine password, idempotently, when the role exists. With the
# role absent (T043's migration is not applied on this stack yet) it says so in one note and returns, so
# `up` goes on and $ENV_FILE is otherwise as it would be (no WORKER_DATABASE_URL written, none removed).
# Never creates the role, never applies a migration, never touches a role that bypasses RLS.
ensure_worker_role() {
  WORKER_PRESENT=""
  check_worker_role_name
  if ! run_to 10 "$TMP/wrole" docker exec "$DB_CONTAINER" psql -U postgres -d postgres -tAc "select rolsuper or rolbypassrls from pg_roles where rolname = '$WORKER_ROLE' and rolcanlogin"; then
    fail "could not look up the worker role $WORKER_ROLE in the database." "$ENV_FILE was not changed."
  fi
  case $(tr -d ' \n' <"$TMP/wrole") in
    f) ;;
    t) fail "the worker role $WORKER_ROLE is a superuser or bypasses Row-Level Security, so I will not use it. $ENV_FILE was not changed." ;;
    *)
      printf '  note  the worker role %s does not exist yet (T043'"'"'s migration is not applied here), so %s was not written; the job worker needs it\n' "$WORKER_ROLE" "$WORKER_URL_VAR"
      return 0
      ;;
  esac
  ensure_worker_password
  # Same way as the application role: \password sends only the SCRAM verifier, the clear text is in
  # neither the server log nor any argv. The stdin file is in $TMP (mode 700).
  RUN_IN=$TMP/worker-password.in
  printf '\\password %s\n%s\n%s\n' "$WORKER_ROLE" "$WORKER_PW" "$WORKER_PW" >"$RUN_IN"
  run_to 10 "$TMP/wrole" docker exec -i "$DB_CONTAINER" psql -U postgres -d postgres -X -q -v ON_ERROR_STOP=1
  _rc=$?
  RUN_IN=""
  rm -f "$TMP/worker-password.in"
  if [ "$_rc" -ne 0 ]; then
    fail "could not set the password of the worker role $WORKER_ROLE." "$ENV_FILE was not changed."
  fi
  WORKER_PRESENT=1
}

# Database hardening no migration can do (`postgres` is not a superuser), run as supabase_admin over
# the container's local socket (pg_hba: trust), SQL on stdin. Fixed statements, no value in any
# of them, idempotent, live for new sessions with no restart (T039). Only called when `db` is the
# only failing line (see cmd_up).
#  - app.settings.jwt_secret: the CLI writes the JWT secret into a database setting that every
#    role can read; no function in the database reads it (S10).
#  - supabase_admin's default grants in public to anon, authenticated and service_role (S3).
harden_db() {
  RUN_IN=$TMP/harden.in
  {
    printf 'begin;\nalter database postgres reset "app.settings.jwt_secret";\n'
    for _o in tables sequences functions; do
      printf 'alter default privileges for role supabase_admin in schema public revoke all on %s from anon, authenticated, service_role;\n' "$_o"
    done
    printf 'commit;\n'
  } >"$RUN_IN"
  run_to 20 "$TMP/harden" docker exec -i "$DB_CONTAINER" psql -U supabase_admin -d postgres -X -q -v ON_ERROR_STOP=1
  _rc=$?
  RUN_IN=""
  rm -f "$TMP/harden.in"
  if [ "$_rc" -ne 0 ]; then
    mask <"$TMP/harden" | head -5
    fail "could not harden the database (the JWT secret setting, supabase_admin's default grants)." "$ENV_FILE and supabase/.env.local were not changed. See docs/runbooks/local-stack.md (the db line)."
  fi
  HARDEN_RAN=1
  printf '  note  hardened the database: removed the JWT secret setting and supabase_admin default grants\n'
}

sync_env() {
  SUPABASE_URL=$(sval API_URL)
  SUPABASE_PUBLISHABLE_KEY=$(sec_val AIBOS_STACK_PUBLISHABLE_KEY)
  SUPABASE_SECRET_KEY=$(sec_val AIBOS_STACK_SECRET_KEY)
  # The CLI's DB_URL is the superuser's. Keep its host, port and database, swap the credentials.
  # awk reads the password from its environment, never its command line (a command line is visible to
  # every local user in `ps`).
  DATABASE_URL=$(sval DB_URL | APP_ROLE=$APP_ROLE API_PW=$API_PW awk '
    match($0, /^[a-z+]+:\/\/[^@\/]*@/) { i = index($0, "://") + 2; print substr($0, 1, i) ENVIRON["APP_ROLE"] ":" ENVIRON["API_PW"] "@" substr($0, RLENGTH + 1) }')
  if [ -z "$SUPABASE_URL" ] || [ -z "$SUPABASE_PUBLISHABLE_KEY" ] || [ -z "$SUPABASE_SECRET_KEY" ] || [ -z "$DATABASE_URL" ]; then
    fail "'supabase status -o env' did not give API_URL and DB_URL, or the secrets file has no keys." "$ENV_FILE was not changed."
  fi
  # The swap above must have taken effect: the URL's user is exactly the application role.
  _user=$(printf '%s' "$DATABASE_URL" | sed -n -E 's#^[a-z+]+://([^:@/]*)[:@].*#\1#p')
  if [ "$_user" != "$APP_ROLE" ]; then
    fail "DATABASE_URL would not connect as $APP_ROLE (the CLI's DB_URL has an unexpected shape)." "$ENV_FILE was not changed."
  fi
  export SUPABASE_URL SUPABASE_PUBLISHABLE_KEY SUPABASE_SECRET_KEY DATABASE_URL

  # A symlinked .env (common in worktrees): write the file it points to and keep the link, so the
  # link is never replaced by a copy and the target keeps its own mode.
  ENV_SHOWN=$ENV_FILE
  if [ -L "$ENV_FILE" ]; then
    _target=$(readlink -f "$ENV_FILE" 2>/dev/null)
    if [ -z "$_target" ]; then
      fail "$ENV_FILE is a symlink and this system cannot resolve it (readlink -f)." "Point ENV_FILE at the real file, for example: ENV_FILE=/path/to/real/.env make up. $ENV_FILE was not changed."
    fi
    ENV_FILE=$_target
  fi

  created=""
  if [ ! -f "$ENV_FILE" ]; then
    [ -f .env.example ] || fail ".env.example is missing, so $ENV_FILE cannot be created."
    (umask 077 && cp .env.example "$ENV_FILE") || fail "could not create $ENV_FILE."
    created=1
  fi

  ENV_TMP=$(mktemp "$(dirname "$ENV_FILE")/.env.sync.XXXXXX") || fail "could not write next to $ENV_FILE."
  awk '
    BEGIN { n = split("SUPABASE_URL SUPABASE_PUBLISHABLE_KEY SUPABASE_SECRET_KEY DATABASE_URL", K, " ") }
    {
      for (i = 1; i <= n; i++) {
        k = K[i]
        # An existing definition: KEY=, with optional leading blanks or "export ". Keep that prefix
        # and a trailing carriage return (CRLF files); anything else on the line is the old value.
        if (match($0, "^[ \t]*(export[ \t]+)?" k "=")) {
          if (!seen[k]) {
            cr = ($0 ~ /\r$/) ? "\r" : ""
            print substr($0, 1, RLENGTH - length(k) - 1) k "=" ENVIRON[k] cr
            seen[k] = 1
          }
          next
        }
      }
      print
    }
    END { for (i = 1; i <= n; i++) if (!seen[K[i]]) print K[i] "=" ENVIRON[K[i]] }
  ' "$ENV_FILE" >"$ENV_TMP" || fail "could not rewrite $ENV_FILE."
  # .env now holds this machine's secret key and database password: mode 600, whatever it was.
  if [ "$(file_mode "$ENV_FILE")" != 600 ]; then
    chmod 600 "$ENV_FILE" && echo "  note  tightened the mode of $ENV_SHOWN to 600"
  fi
  chmod 600 "$ENV_TMP"

  if cmp -s "$ENV_FILE" "$ENV_TMP"; then
    rm -f "$ENV_TMP"
    ENV_TMP=""
    printf '  ok    %-9s %-46s %s\n' env "$ENV_SHOWN" "up to date"
  else
    changed=""
    for k in $SYNC_KEYS; do
      new=$(sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?$k=//p" "$ENV_TMP" | head -1)
      old=$(sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?$k=//p" "$ENV_FILE" | head -1)
      [ "$new" = "$old" ] || changed="${changed:+$changed, }$k"
    done
    mv "$ENV_TMP" "$ENV_FILE" || fail "could not replace $ENV_FILE."
    ENV_TMP=""
    printf '  ok    %-9s %-46s %s\n' env "$ENV_SHOWN" "${created:+created from .env.example; }updated: ${changed:-line order only}"
  fi
}

# NAME=VALUE into .env, after sync_env (which resolved a symlinked .env into ENV_FILE and made it mode
# 600). One line: an existing definition is replaced in place (keeping an "export " prefix and a CRLF
# ending), a later duplicate is dropped, a missing one is appended; every other byte stays. The value goes
# to awk through its environment, never its command line, and is never printed. LABEL is the line's tag.
put_env_value() {
  _name=$1
  _label=$3
  GEN_TMP=$(mktemp "$(dirname "$ENV_FILE")/.env.put.XXXXXX") || fail "could not write next to $ENV_FILE."
  chmod 600 "$GEN_TMP"
  PUT_VALUE=$2 PUT_NAME=$_name awk '
    {
      k = ENVIRON["PUT_NAME"]
      if (match($0, "^[ \t]*(export[ \t]+)?" k "=")) {
        if (!seen) {
          cr = ($0 ~ /\r$/) ? "\r" : ""
          print substr($0, 1, RLENGTH - length(k) - 1) k "=" ENVIRON["PUT_VALUE"] cr
          seen = 1
        }
        next
      }
      print
    }
    END { if (!seen) print ENVIRON["PUT_NAME"] "=" ENVIRON["PUT_VALUE"] }
  ' "$ENV_FILE" >"$GEN_TMP" || fail "could not rewrite $ENV_FILE."
  if cmp -s "$ENV_FILE" "$GEN_TMP"; then
    rm -f "$GEN_TMP"
    GEN_TMP=""
    printf '  ok    %-9s %-46s %s\n' "$_label" "${ENV_SHOWN:-$ENV_FILE}" "$_name up to date"
  else
    mv "$GEN_TMP" "$ENV_FILE" || fail "could not replace $ENV_FILE."
    GEN_TMP=""
    printf '  ok    %-9s %-46s %s\n' "$_label" "${ENV_SHOWN:-$ENV_FILE}" "$_name written (not printed)"
  fi
}

# CONNECTION_CREDENTIALS_KEY into .env (T303).
write_credentials_env() {
  _v=$(cred_val)
  [ -n "$_v" ] || fail "$SEC_CRED has no key." "Run: make up"
  put_env_value "$CRED_VAR" "$_v" creds-env
}

# WORKER_DATABASE_URL into .env (T043), when the worker role exists: the CLI's DB_URL with the worker
# role and its password in place of the superuser's (the host, port and database stay), the same shape
# as DATABASE_URL. Never printed.
write_worker_env() {
  [ -n "$WORKER_PRESENT" ] || return 0
  _u=$(sval DB_URL | WORKER_ROLE=$WORKER_ROLE WORKER_PW=$WORKER_PW awk '
    match($0, /^[a-z+]+:\/\/[^@\/]*@/) { i = index($0, "://") + 2; print substr($0, 1, i) ENVIRON["WORKER_ROLE"] ":" ENVIRON["WORKER_PW"] "@" substr($0, RLENGTH + 1) }')
  _user=$(printf '%s' "$_u" | sed -n -E 's#^[a-z+]+://([^:@/]*)[:@].*#\1#p')
  if [ -z "$_u" ] || [ "$_user" != "$WORKER_ROLE" ]; then
    fail "$WORKER_URL_VAR would not connect as $WORKER_ROLE (the CLI's DB_URL has an unexpected shape)." "$WORKER_URL_VAR was not written."
  fi
  put_env_value "$WORKER_URL_VAR" "$_u" worker-env
}

# supabase/.env.local (git-ignored, mode 600): the CLI reads it for env(). A manual `supabase
# migration up` in a worktree has none of the per-machine values in its shell, and without the signing
# key path every CLI command fails (F1). Only the managed lines below are written here (the signing key
# path, and the three Google lines of T215: empty and `false` when Google is off, so a manual
# `supabase start` agrees with `make up`); any other line (the file is also where OPENAI_API_KEY, S3_*
# and so on go) is kept. The script's own environment wins over it. The values go to awk through its
# environment, never its command line.
write_cli_env() {
  _f=supabase/.env.local
  if [ -L "$_f" ] || { [ -e "$_f" ] && [ ! -f "$_f" ]; }; then
    fail "$_f is a symlink or not a regular file, so I will not write to it." "Remove it, then run: make up. $ENV_FILE was not changed."
  fi
  { [ -f "$_f" ] && cat "$_f"; true; } | AIBOS_STACK_SIGNING_KEYS_PATH=$SEC_JWK STACK_VARS=$STACK_VARS STACK_NAME=$STACK_NAME awk '
    BEGIN {
      n = split("AIBOS_STACK_SIGNING_KEYS_PATH SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_ID SUPABASE_AUTH_EXTERNAL_GOOGLE_CLIENT_SECRET SUPABASE_AUTH_EXTERNAL_GOOGLE_ENABLED", keys, " ")
      # Which stack a manual command reaches (T391): written for another stack, taken out again on main.
      m = split(ENVIRON["STACK_VARS"], extra, " ")
      for (i = 1; i <= m; i++) if (ENVIRON["STACK_NAME"] != "main") keys[++n] = extra[i]; else gone[++g] = extra[i]
    }
    {
      for (i = 1; i <= g; i++) if ($0 ~ "^[ \t]*" gone[i] "=") next
      for (i = 1; i <= n; i++) {
        if ($0 ~ "^[ \t]*" keys[i] "=") {
          if (!seen[keys[i]]) print keys[i] "=" ENVIRON[keys[i]]
          seen[keys[i]] = 1
          next
        }
      }
      print
    }
    END { for (i = 1; i <= n; i++) if (!seen[keys[i]]) print keys[i] "=" ENVIRON[keys[i]] }
  ' >"$TMP/cli.env"
  if [ -f "$_f" ] && [ "$(file_mode "$_f")" != 600 ]; then
    chmod 600 "$_f" && echo "  note  tightened the mode of $_f to 600"
  fi
  if cmp -s "$TMP/cli.env" "$_f" 2>/dev/null; then
    printf '  ok    %-9s %-46s %s\n' cli-env "$_f" "up to date"
  else
    GEN_TMP=$(umask 077 && mktemp "supabase/.env.local.XXXXXX") && cp "$TMP/cli.env" "$GEN_TMP" && mv "$GEN_TMP" "$_f" || fail "could not write $_f." "$ENV_FILE was not changed."
    GEN_TMP=""
    printf '  ok    %-9s %-46s %s\n' cli-env "$_f" "written (for manual supabase commands)"
  fi
}

# ---------------------------------------------------------------------------------------------

final_line() {
  # final_line: prints STACK: up, or STACK: unhealthy and exits 1
  if [ -n "$UNHEALTHY$STORAGE_BAD" ]; then
    printf 'STACK: unhealthy - %s\n' "$UNHEALTHY${STORAGE_BAD:+${UNHEALTHY:+, }files}"
    if [ -z "$UNHEALTHY" ]; then
      printf '  Supabase is healthy; the file server for documents is not. See the files line above.\n'
      exit 1
    fi
    if [ -n "$(stopped_containers)" ]; then
      printf '  A container has stopped. Run: make up (it restarts the stack; your data is kept)\n'
    else
      case $UNHEALTHY in
        *keys* | *"data api"*) printf '  The stack was not changed; %s\n' "$RESTART_MSG" ;;
        db)
          if [ -n "$DB_UNFIXABLE" ]; then
            printf '  make up cannot remove it; see docs/runbooks/local-stack.md (the db line)\n'
          elif [ -n "$HARDEN_RAN" ]; then
            printf '  make up ran the hardening and the check still fails; see docs/runbooks/local-stack.md (the db line)\n'
          else
            printf '  Run: make up (no restart needed)\n'
          fi ;;
        *) printf '  Try again in a few seconds (a service may still be starting). If it stays unhealthy, the owner runs: make down && make up\n' ;;
      esac
    fi
    exit 1
  fi
  echo "STACK: up"
}

cmd_status() {
  require_docker status
  require_cli
  load_stack_env
  if [ -z "$(project_containers)" ]; then
    echo "STACK: down - run make up"
    exit 1
  fi
  printf 'Supabase local stack (%s, project %s)\n' "$STACK_NAME" "$PROJECT_ID"
  health_report
  final_line
}

cmd_up() {
  check_app_role_name
  check_worker_role_name
  # In a worktree `.git` is a file. The owner's app runs in the main checkout, where it is a folder (T393).
  if [ "$STACK_NAME" != main ] && [ -d .git ]; then
    fail "this is the main checkout, where the app runs: on the $STACK_NAME stack it would show an empty database." "Use a worktree (git worktree add), or stay on the main stack: make up STACK=main. Nothing was changed."
  fi
  if [ "$STACK_NAME" != "$ENV_STACK" ] && [ -L "$ENV_FILE" ]; then
    fail "$ENV_FILE is a symlink, so every checkout that shares it would move to the $STACK_NAME stack too." "Give this worktree a .env of its own (remove the link), then run: make up STACK=$STACK_NAME. Nothing was changed."
  fi
  require_docker up
  require_cli
  take_lock
  printf 'Supabase local stack (%s, project %s)\n' "$STACK_NAME" "$PROJECT_ID"
  ensure_secrets
  ensure_credentials_key
  load_stack_env
  [ -n "$SECRETS_OK" ] || fail "the secrets files changed while I was starting, so I will not start the stack with placeholder values." "Run: make up"
  # Before the health report, which has its line. It never restarts or touches Supabase (T378).
  storage_up

  # A running stack whose only failing line is `db` is "already running": harden_db fixes it below.
  if [ -n "$(project_containers)" ] && { health_report >"$TMP/report" 2>&1 || [ "$UNHEALTHY" = db ]; }; then
    echo "Stack is already running; not restarting it."
  else
    if [ -n "$(project_containers)" ] && [ -z "$(stopped_containers)" ]; then
      # Every container is running but a check failed (slow service, still starting). Stopping a
      # stack that may be in use would do more harm than reporting it.
      cat "$TMP/report"
      final_line
    fi
    if [ -n "$(project_containers -a)" ]; then
      # A container of ours is stopped or was never started (one was stopped, a start was cut
      # short). `supabase start` refuses to touch a half-running stack, so stop it first. Data stays.
      echo "The stack is only partly running; restarting it (your data is kept)."
      {
        sb stop 2>&1
        echo $? >"$TMP/stop.rc"
      } | cli_progress
      if [ "$(cat "$TMP/stop.rc" 2>/dev/null)" != 0 ] || [ -n "$(project_containers -a)" ]; then
        fail "could not clear the half-running stack." "The owner runs: make down, then make up. If that fails too, look at: docker ps -a"
      fi
    fi
    check_ports
    echo "Starting the stack. The first run downloads the Docker images (a few GB) and can take several minutes."
    {
      sb start 2>&1
      echo $? >"$TMP/start.rc"
    } | cli_progress
    if [ "$(cat "$TMP/start.rc" 2>/dev/null)" != 0 ]; then
      fail "supabase start did not finish." "The owner runs: make down, then make up. (Output above, keys masked.)"
    fi
  fi

  health_report >"$TMP/report" 2>&1 || true
  if [ "$UNHEALTHY" = db ]; then
    harden_db
    health_report || true
  else
    cat "$TMP/report"
  fi
  # The passwords and .env are changed only on the hardened stack: on a stack that still runs the
  # old config they would break every worktree that has not moved yet (the password would flip
  # between the old and the new value).
  if [ -z "$UNHEALTHY" ]; then
    ensure_app_role
    ensure_worker_role
    write_cli_env
    sync_env
    # The tests and the evals read this line to find the same stack's container (T391). Main needs none.
    if [ "$STACK_NAME" != main ] || grep -q '^AIBOS_STACK=' "$ENV_FILE"; then
      put_env_value AIBOS_STACK "$STACK_NAME" stack-env
    fi
    # Moved: the two writers below skip a value they do not have, and the other stack's must not stay in its place.
    if [ "$STACK_NAME" != "$ENV_STACK" ]; then
      for _v in "$WORKER_URL_VAR" STORAGE_ENDPOINT_URL $STORAGE_KEY_NAMES; do
        case $_v in STORAGE_ROOT_*) ;; *) put_env_value "$_v" "" moved >/dev/null ;; esac
      done
    fi
    write_credentials_env
    write_worker_env
    storage_write_env
  fi
  final_line
}

cmd_down() {
  require_docker down
  require_cli
  take_lock
  load_stack_env
  # Our S3 server first: it stops whether or not Supabase is running, and never holds it back (T378).
  _files_left=""
  storage_down || _files_left=1
  if [ -z "$(project_containers -a)" ]; then
    [ -z "$_files_left" ] || { echo "Stack did NOT stop cleanly. Check: docker ps"; exit 1; }
    echo "Stack is already stopped."
    exit 0
  fi
  {
    sb stop 2>&1
    echo $? >"$TMP/stop.rc"
  } | cli_progress
  if [ "$(cat "$TMP/stop.rc" 2>/dev/null)" != 0 ] || [ -n "$(project_containers)" ] || [ -n "$_files_left" ]; then
    echo "Stack did NOT stop cleanly. Check: docker ps"
    exit 1
  fi
  echo "Stack stopped. Your data is kept; make up starts it again."
}

case "$cmd" in
  up) cmd_up ;;
  down) cmd_down ;;
  status) cmd_status ;;
esac
