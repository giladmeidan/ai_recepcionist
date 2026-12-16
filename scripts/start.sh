#!/bin/sh
# `make start` (T067): start the local stack, then the API, the web app and (T206) the job
# worker (documents and websites) together in this terminal. Ctrl-C stops all three; the stack keeps running (`make down` stops it).
# POSIX sh (macOS default).

cd "$(dirname "$0")/.." || exit 1

API_PORT=8010
WEB_PORT=3000

die() {
  printf 'start: %s\n' "$1" >&2
  exit 1
}
node_major() {
  node -v 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/'
}

# The web app needs Node 24. A fresh terminal may be on another version, so ask nvm for it.
if [ "$(node_major)" != 24 ]; then
  nvm_sh="${NVM_DIR:-$HOME/.nvm}/nvm.sh"
  # shellcheck disable=SC1090
  [ -s "$nvm_sh" ] && . "$nvm_sh" && nvm use 24 >/dev/null
  [ "$(node_major)" = 24 ] || die "Node 24 is needed; run: nvm install 24 && nvm use 24"
fi

for port in "$API_PORT" "$WEB_PORT"; do
  if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    die "port $port is already in use (is the app already running?); see: lsof -nP -iTCP:$port -sTCP:LISTEN"
  fi
done

sh scripts/stack.sh up
stack_status=$?
[ "$stack_status" = 130 ] && exit 130
[ "$stack_status" = 0 ] || die "the local stack did not start; see the reason above"

# `uv run` and `pnpm run` start the real servers as child processes, so stop the whole tree.
# Known limit: if `uv` or `pnpm` itself is killed, its children can outlive it.
STOP_SECONDS=10
list_tree() {
  for child in $(pgrep -P "$1"); do
    list_tree "$child"
  done
  echo "$1"
}
any_alive() {
  for pid in "$@"; do
    kill -0 "$pid" 2>/dev/null && return 0
  done
  return 1
}
api_pid=
web_pid=
worker_pid=
stop_servers() {
  trap '' INT TERM HUP
  pids=$(for root in $api_pid $web_pid $worker_pid; do list_tree "$root"; done)
  # shellcheck disable=SC2086
  kill $pids 2>/dev/null
  waited=0
  # shellcheck disable=SC2086
  while [ "$waited" -lt "$STOP_SECONDS" ] && any_alive $pids; do
    sleep 1
    waited=$((waited + 1))
  done
  # Force whatever ignored the polite stop, so this command never hangs.
  # shellcheck disable=SC2086
  kill -9 $pids 2>/dev/null
  wait
}
trap 'stop_servers; exit 0' INT TERM HUP

# --timeout-graceful-shutdown: uvicorn waits for open connections (a chat stream is one)
# before the app's own shutdown ends the running turns; that wait, the turns' 5 s grace
# and the writes must fit inside STOP_SECONDS (a test pins the sum).
# The API also gets the local demo calendar (T301): the playground books in it, in memory (gone when this
# stops). `CALENDAR_DEMO=1` with an explicit `APP_ENV=local`; any other APP_ENV and the API refuses to start.
# T315 step 5: and the WhatsApp webhook, on, with the two LOCAL TEST values (the same two as
# `scripts/whatsapp_sim.py`; no real secret exists before T318). The values are given here on the command
# line, so a Meta secret in `.env` (T318) never reaches the simulator, and the simulator's never reaches Meta.
WHATSAPP_ENV="WHATSAPP_WEBHOOK_ENABLED=1 WHATSAPP_SIM=1 WHATSAPP_APP_SECRET=local-test-app-secret WHATSAPP_VERIFY_TOKEN=local-test-verify-token"
# shellcheck disable=SC2086
env APP_ENV=local CALENDAR_DEMO=1 $WHATSAPP_ENV uv run --locked --all-packages uvicorn --factory aibos_api.app:create_app \
  --host 127.0.0.1 --port "$API_PORT" --timeout-graceful-shutdown 2 &
api_pid=$!
pnpm --config.verify-deps-before-run=error --filter @aibos/web --fail-if-no-match run dev -p "$WEB_PORT" &
web_pid=$!
# The worker reads uploaded documents (`sources.extract`, T206). It waits for a running
# job up to 20 s when it stops; STOP_SECONDS is shorter, so a job still running at Ctrl-C
# is cut off and the source shows as stalled after 15 minutes (queue it again).
# It also reads the websites (`sources.read_website`, T207). On this local stack, and only on the worker, the
# invented `.example` sites of the demo (`https://dana-salon.example`) are read from files with no network:
# `WEBSITE_DEMO_SITES=1` with an explicit `APP_ENV=local` (any other APP_ENV, and the worker refuses to start).
# Every other address is read through the guarded fetcher. The API process never gets WEBSITE_DEMO_SITES.
# T315: the worker also gets `CALENDAR_DEMO=1`, so a WhatsApp turn books in the same local demo calendar as the
# playground (each read takes in the `bookings` rows, so the two refuse each other's slots).
# T315 step 5: the worker answers WhatsApp through the simulator's adapter (`WHATSAPP_SIM=1`, which like the
# demo calendar needs an explicit `APP_ENV=local`): her replies go to the window of `make whatsapp-sim`.
# T457: the worker charges on the demo payment gateway (`PAYMENTS_DEMO=1`, which like the demo calendar needs an
# explicit `APP_ENV=local`; a fake whose outcome is the demo card's, `make billing-card`), and its billing tick runs every
# 5 seconds, not 5 minutes, so `make billing-collect` shows a charge in a moment.
# T458: `BILLING_ENFORCEMENT=shadow make start` makes the worker record, after each reply, what the plan would have
# limited (`make billing-shadow` prints it). Off by default; `enforce` is refused by the worker's settings.
# shellcheck disable=SC2086
env APP_ENV=local WEBSITE_DEMO_SITES=1 CALENDAR_DEMO=1 PAYMENTS_DEMO=1 BILLING_TICK_SECONDS=5 \
  BILLING_ENFORCEMENT="${BILLING_ENFORCEMENT:-off}" $WHATSAPP_ENV \
  uv run --locked --all-packages python -m aibos_workers &
worker_pid=$!

printf '\nstart: web http://127.0.0.1:%s  api http://127.0.0.1:%s/health  worker running  (Ctrl-C stops all)\n\n' \
  "$WEB_PORT" "$API_PORT"
printf 'start: WhatsApp simulator is on; in another terminal:  make whatsapp-sim\n\n'

# If any of the three exits, stop the others and fail.
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null \
  && kill -0 "$worker_pid" 2>/dev/null; do
  sleep 1
done
stop_servers
die "a server or the worker stopped; its output is above"
