#!/bin/sh
# Local Supabase stack: up | down | status.   POSIX sh (macOS default), no host psql or jq.
#
#   up      start the stack if it is not healthy, sync the four local values into .env, report health
#           (DATABASE_URL is the application role aibos_api, never the superuser; ADR-017)
#   down    stop this project's containers; the data volumes are kept
#   status  the health half of `up`: starts nothing, changes nothing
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
# Default local ports, as in supabase/config.jsonc (api, db, studio, mailpit web UI).
PORTS="54321:api 54322:postgres 54323:studio 54324:mailpit"
# The login role the API connects as (created by the T006 migration, never by this script), and
# the fixed password of this local stack. A committed local test value: it only works against the
# loopback-only local database, and no migration holds it (migrations reach hosted at M4).
# STACK_APP_ROLE exists so a test can point the script at a role that does not exist. It may only
# name aibos_api or aibos_api_<something>: never postgres or any other existing role, because the
# script sets this role's password and writes it into DATABASE_URL.
APP_ROLE=${STACK_APP_ROLE:-aibos_api}
APP_PASSWORD=aibos_api_local
# Containers that must not be running: the services switched off in config.jsonc.
FORBIDDEN='realtime|edge_runtime|edge-runtime|analytics|logflare|vector|pooler|supavisor|imgproxy'

cmd=${1:-}
TMP=""
ENV_TMP=""
LOCK_DIR=""
cleanup() {
  [ -n "$ENV_TMP" ] && rm -f "$ENV_TMP"
  [ -n "$LOCK_DIR" ] && rm -rf "$LOCK_DIR"
  [ -n "$TMP" ] && rm -rf "$TMP"
}
trap cleanup EXIT
trap 'printf "\nSTACK: fail - interrupted. Run make up again; if that fails, run make down and then make up.\n"; exit 130' INT TERM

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
DB_CONTAINER=supabase_db_$PROJECT_ID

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

# Replace key material in text from the CLI, so logs and evidence never hold a full key.
mask() {
  sed -E 's/sb_(secret|publishable)_[A-Za-z0-9_-]+/sb_\1_.../g; s/eyJ[A-Za-z0-9_-]{10,}(\.[A-Za-z0-9_-]+)*/eyJ.../g'
}

# Progress of `supabase start` / `stop` without Docker's layer-by-layer noise, and without the
# summary box it prints at the end (it lists keys; the health report below replaces it).
cli_progress() {
  awk '
    /^(Started|supabase) .*local development setup/ { done = 1 }
    done { next }
    /^[0-9a-f]{12}: / { next }
    /^(Digest|Status): / { next }
    /^[a-z0-9.\/-]+:[A-Za-z0-9._-]+$/ { next }
    { print; fflush() }
  ' | mask
}

# run_to SECONDS OUTFILE cmd args... : run with a time limit. Returns the command's status, or 124.
run_to() {
  _t=$1
  _o=$2
  shift 2
  "$@" >"$_o" 2>&1 &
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
      fail "port $port ($name) is already in use by $holder." "Free it (for example: kill $pid, or stop that program), then run: make up. Ports used: 54321-54324."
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
  _a=$(printf '\000\000\000\010\004\322\026\057' | nc -w 2 127.0.0.1 54322 2>/dev/null | head -c 1)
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

# Value of one key in $ENV_FILE (only that line is read).
env_file_val() {
  [ -f "$ENV_FILE" ] && sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?$1=//p" "$ENV_FILE" | head -1 | tr -d '\r'
}

health_report() {
  UNHEALTHY=""
  docker ps --format '{{.Names}}' >"$TMP/running" 2>/dev/null
  # `status -o env` leaves the keys out while a service is down, so fall back to the keys already
  # written to .env (they stay the same across restarts) to still test what is running.
  STATUS_NOTE=""
  read_status
  [ -n "$STATUS_NOTE" ] && printf '  note  %s\n' "$STATUS_NOTE"
  api=$(sval API_URL)
  pub=$(sval PUBLISHABLE_KEY)
  sec=$(sval SECRET_KEY)
  api=${api:-http://127.0.0.1:54321}
  pub=${pub:-$(env_file_val SUPABASE_PUBLISHABLE_KEY)}
  sec=${sec:-$(env_file_val SUPABASE_SECRET_KEY)}

  m=$(missing_containers db)
  if [ -n "$m" ]; then
    line_fail postgres "127.0.0.1:54322" "container ${m}is not running"
  elif run_to 10 "$TMP/pg" docker exec "$DB_CONTAINER" psql -U postgres -d postgres -tAc 'show server_version'; then
    # The query ran inside the container. DATABASE_URL uses the host port, so also speak the
    # Postgres protocol to it (an SSLRequest; a live server answers S or N).
    host_postgres_answers
    case $? in
      0) line_ok postgres "127.0.0.1:54322" "PostgreSQL $(tr -d ' \n' <"$TMP/pg"), host port answers" ;;
      2)
        line_ok postgres "127.0.0.1:54322" "PostgreSQL $(tr -d ' \n' <"$TMP/pg") (query inside the container)"
        printf '  note  postgres host port 54322 was not checked (nc not found)\n'
        ;;
      *) line_fail postgres "127.0.0.1:54322" "query works inside the container but host port 54322 does not answer" ;;
    esac
  else
    line_fail postgres "127.0.0.1:54322" "query through docker exec failed"
  fi

  m=$(missing_containers kong rest)
  if [ -n "$m" ]; then
    line_fail api "$api" "container ${m}is not running"
  elif [ -z "$pub" ]; then
    line_fail api "$api" "no publishable key to test with (run make up)"
  else
    expect_http api "$api/rest/v1/" "$pub" "200" "gateway and data API answer with the publishable key"
  fi

  m=$(missing_containers auth)
  if [ -n "$m" ]; then
    line_fail auth "$api/auth/v1/health" "container ${m}is not running"
  elif [ -z "$pub" ]; then
    line_fail auth "$api/auth/v1/health" "no publishable key to test with (run make up)"
  else
    expect_http auth "$api/auth/v1/health" "$pub" "200" "GoTrue health"
  fi

  m=$(missing_containers storage)
  if [ -n "$m" ]; then
    line_fail storage "$api/storage/v1/bucket" "container ${m}is not running"
  elif [ -z "$sec" ]; then
    line_fail storage "$api/storage/v1/bucket" "no secret key to test with (run make up)"
  else
    expect_http storage "$api/storage/v1/bucket" "$sec" "200" "bucket list with the secret key"
  fi

  m=$(missing_containers studio pg_meta)
  if [ -n "$m" ]; then
    line_fail studio "http://127.0.0.1:54323/" "container ${m}is not running"
  else
    expect_http studio "http://127.0.0.1:54323/" "" "200 301 302 307 308" "Studio"
  fi

  m=$(missing_containers inbucket)
  if [ -n "$m" ]; then
    line_fail mailpit "http://127.0.0.1:54324/api/v1/info" "container ${m}is not running"
  else
    expect_http mailpit "http://127.0.0.1:54324/api/v1/info" "" "200" "mail catcher"
  fi

  extra=$(project_containers | grep -E "$FORBIDDEN")
  if [ -n "$extra" ]; then
    line_fail config "supabase/config.jsonc" "services that should be off are running: $(echo "$extra" | tr '\n' ' ')"
  else
    printf '  ok    %-9s %-46s %s\n' off "supabase/config.jsonc" "realtime, edge runtime, analytics, pooler not running"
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

# Sets the local password of the application role, idempotently, and fails (STACK: fail, .env
# untouched) when the role is missing. It never applies a migration itself: worktrees on different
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
  if ! run_to 10 "$TMP/role" docker exec "$DB_CONTAINER" psql -U postgres -d postgres -v ON_ERROR_STOP=1 -c "alter role \"$APP_ROLE\" password '$APP_PASSWORD'"; then
    fail "could not set the password of the application role $APP_ROLE." "$ENV_FILE was not changed."
  fi
}

sync_env() {
  SUPABASE_URL=$(sval API_URL)
  SUPABASE_PUBLISHABLE_KEY=$(sval PUBLISHABLE_KEY)
  SUPABASE_SECRET_KEY=$(sval SECRET_KEY)
  # The CLI's DB_URL is the superuser's. Keep its host, port and database, swap the credentials.
  DATABASE_URL=$(sval DB_URL | sed -E "s#^([a-z+]+://)[^@/]*@#\1$APP_ROLE:$APP_PASSWORD@#")
  if [ -z "$SUPABASE_URL" ] || [ -z "$SUPABASE_PUBLISHABLE_KEY" ] || [ -z "$SUPABASE_SECRET_KEY" ] || [ -z "$DATABASE_URL" ]; then
    fail "'supabase status -o env' did not give API_URL, PUBLISHABLE_KEY, SECRET_KEY and DB_URL." "$ENV_FILE was not changed."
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
  chmod "$(file_mode "$ENV_FILE")" "$ENV_TMP"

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

# ---------------------------------------------------------------------------------------------

final_line() {
  # final_line: prints STACK: up, or STACK: unhealthy and exits 1
  if [ -n "$UNHEALTHY" ]; then
    printf 'STACK: unhealthy - %s\n' "$UNHEALTHY"
    if [ -n "$(stopped_containers)" ]; then
      printf '  A container has stopped. Run: make up (it restarts the stack; your data is kept)\n'
    else
      printf '  Try again in a few seconds (a service may still be starting). If it stays unhealthy: make down && make up\n'
    fi
    exit 1
  fi
  echo "STACK: up"
}

cmd_status() {
  require_docker status
  require_cli
  if [ -z "$(project_containers)" ]; then
    echo "STACK: down - run make up"
    exit 1
  fi
  printf 'Supabase local stack (project %s)\n' "$PROJECT_ID"
  health_report
  final_line
}

cmd_up() {
  check_app_role_name
  require_docker up
  require_cli
  take_lock
  printf 'Supabase local stack (project %s)\n' "$PROJECT_ID"

  if [ -n "$(project_containers)" ] && health_report >"$TMP/report" 2>&1; then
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
        fail "could not clear the half-running stack." "Run: make down, then make up. If that fails too, look at: docker ps -a"
      fi
    fi
    check_ports
    echo "Starting the stack. The first run downloads the Docker images (a few GB) and can take several minutes."
    {
      sb start 2>&1
      echo $? >"$TMP/start.rc"
    } | cli_progress
    if [ "$(cat "$TMP/start.rc" 2>/dev/null)" != 0 ]; then
      fail "supabase start did not finish." "Run: make down, then make up. (Output above, keys masked.)"
    fi
  fi

  health_report || true
  if [ -z "$UNHEALTHY" ]; then
    ensure_app_role
    sync_env
  fi
  final_line
}

cmd_down() {
  require_docker down
  require_cli
  take_lock
  if [ -z "$(project_containers -a)" ]; then
    echo "Stack is already stopped."
    exit 0
  fi
  {
    sb stop 2>&1
    echo $? >"$TMP/stop.rc"
  } | cli_progress
  if [ "$(cat "$TMP/stop.rc" 2>/dev/null)" != 0 ] || [ -n "$(project_containers)" ]; then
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
