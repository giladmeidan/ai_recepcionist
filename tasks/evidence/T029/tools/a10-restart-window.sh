#!/bin/bash
# T029 A10: the restart window. Run it AFTER the orchestrator has restarted the Supabase stack
# (`make down && make up`), from the T029 worktree, with Node 24 (`nvm use`). Under 5 minutes.
#
#   bash tasks/evidence/T029/tools/a10-restart-window.sh
#
# What it does and never does:
# - It builds the web app (always, a stale build would test old code) and starts its own
#   `next start` on 127.0.0.1:$WEB_PORT (default 3000: the allow-list admits only localhost:3000).
#   If that port is busy it aborts and says who holds it; it never touches another server.
# - It kills only the process it started, and deletes only its own `t029-$RUN-` users and
#   `to:"t029-$RUN-"` Mailpit messages. It never calls `DELETE /api/v1/messages`.
# - It prints no token, cookie value or key.
# Exit status: 0 when every check passed, 1 when a check failed, 2 when it could not run.
set -u
cd "$(git rev-parse --show-toplevel)" || exit 2
T=tasks/evidence/T029/tools
RUN="w$(date +%H%M%S)"
PREFIX="t029-$RUN-"
KNOWN="${PREFIX}known@example.com"
WEB_PORT="${WEB_PORT:-3000}"
TMP="$(mktemp -d)"
WEB_PID=""
PASS=0
FAIL=0
SKIP=0
CLEANED=0

ok()   { echo "PASS  $1"; PASS=$((PASS + 1)); }
bad()  { echo "FAIL  $1"; FAIL=$((FAIL + 1)); }
skip() { echo "SKIP  $1"; SKIP=$((SKIP + 1)); }

cleanup() {
  [ "$CLEANED" -eq 1 ] && return
  CLEANED=1
  echo "== clean up (own run only: $PREFIX)"
  if [ -n "$WEB_PID" ]; then
    pkill -P "$WEB_PID" 2>/dev/null
    kill "$WEB_PID" 2>/dev/null
    wait "$WEB_PID" 2>/dev/null
  fi
  docker exec supabase_db_ai_recepcionist psql -U postgres -tAc \
    "delete from auth.users where email like '${PREFIX}%'" >/dev/null 2>&1
  curl -s -X DELETE "http://127.0.0.1:54324/api/v1/search?query=to:%22${PREFIX}%22" >/dev/null 2>&1
  echo "users left for this run: $(docker exec supabase_db_ai_recepcionist psql -U postgres -tAc \
    "select count(*) from auth.users where email like '${PREFIX}%'" 2>/dev/null)"
  if [ -n "$WEB_PID" ]; then
    echo "our web (pid $WEB_PID) still running: $(kill -0 "$WEB_PID" 2>/dev/null && echo yes || echo no)"
  fi
  rm -rf "$TMP"
}
trap cleanup EXIT INT TERM

abort() { echo "ABORT: $1" >&2; exit 2; }

# A direct call to Auth for $KNOWN, as an attacker could make it (no key is needed on /auth/v1/*).
# $1 = the redirect_to value, already URL-encoded. Clears this run's mailbox first, so the one message
# left afterwards is the answer to this call.
direct_recover() {
  curl -s -X DELETE "http://127.0.0.1:54324/api/v1/search?query=to:%22${PREFIX}%22" >/dev/null
  local challenge
  challenge=$(openssl rand -hex 24 | openssl dgst -sha256 -binary | openssl base64 -A | tr '+/' '-_' | tr -d '=')
  curl -s -o /dev/null -w "   POST /auth/v1/recover -> HTTP %{http_code}\n" -X POST \
    "http://127.0.0.1:54321/auth/v1/recover?redirect_to=$1" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$KNOWN\",\"code_challenge\":\"$challenge\",\"code_challenge_method\":\"s256\"}"
  sleep 1.2
}
decoded_redirect() { python3 $T/mailcheck.py "$PREFIX" --wait 5 | grep "DECODED redirect_to" | sed -E 's/sb_flow_id=[0-9a-f]+/sb_flow_id=<id>/'; }

echo "== preflight"
command -v lsof >/dev/null && command -v python3 >/dev/null && command -v openssl >/dev/null || abort "needs lsof, python3 and openssl"
HOLDER=$(lsof -nP -iTCP:"$WEB_PORT" -sTCP:LISTEN 2>/dev/null | tail -n +2 | head -1)
[ -z "$HOLDER" ] || abort "port $WEB_PORT is busy ($HOLDER). Stop that server yourself, or set WEB_PORT. Note: only localhost:3000 is on the allow-list, so W2's web request needs 3000."

echo "== W4. make status shows every service ok"
if make status >"$TMP/status.txt" 2>&1 && grep -q "STACK: up" "$TMP/status.txt"; then
  tail -2 "$TMP/status.txt"; ok "W4 make status: STACK: up"
else
  tail -5 "$TMP/status.txt"; bad "W4 make status"
fi

echo "== W1. GOTRUE_URI_ALLOW_LIST is exactly http://localhost:3000/**"
LIST=$(docker exec supabase_auth_ai_recepcionist printenv GOTRUE_URI_ALLOW_LIST)
echo "GOTRUE_URI_ALLOW_LIST=$LIST"
if [ "$LIST" = "http://localhost:3000/**" ]; then ok "W1 the allow-list is the one entry"; else bad "W1 allow-list (expected exactly http://localhost:3000/**)"; fi

echo "== build the web app (always)"
pnpm --filter @aibos/web build >"$TMP/build.log" 2>&1 || { tail -30 "$TMP/build.log"; abort "the web build failed"; }
echo "built"

echo "== start the web app on 127.0.0.1:$WEB_PORT"
bash -c "cd apps/web && exec env NEXT_TELEMETRY_DISABLED=1 ./node_modules/.bin/next start -H 127.0.0.1 -p $WEB_PORT" >"$TMP/web.log" 2>&1 &
WEB_PID=$!
UP=0
for _ in $(seq 1 40); do
  curl -s -o /dev/null "http://127.0.0.1:$WEB_PORT/en/forgot-password" && { UP=1; break; }
  kill -0 "$WEB_PID" 2>/dev/null || break
  sleep 1
done
[ "$UP" -eq 1 ] || { tail -20 "$TMP/web.log"; abort "the web app did not answer on port $WEB_PORT within 40 s"; }

echo "== make a test user ($KNOWN)"
bash $T/mkuser.sh "$KNOWN" 'Old-pass-a10-AAA' || abort "could not create the test user"

echo "== W2. Auth accepts http://localhost:3000/** (direct call, redirect_to on localhost:3000)"
direct_recover "http%3A%2F%2Flocalhost%3A3000%2Fen%2Fauth%2Frecovery%3Fsb_flow_id%3Dw2"
OUT=$(decoded_redirect); echo "$OUT"
if echo "$OUT" | grep -q "DECODED redirect_to: http://localhost:3000/en/auth/recovery?sb_flow_id="; then
  ok "W2 redirect_to kept: http://localhost:3000/en/auth/recovery?sb_flow_id=..."
else
  bad "W2 localhost:3000 was not accepted (Auth fell back to site_url?). Is the stack restarted with the new config?"
fi

echo "== W2-web. the same through the page, a request from http://localhost:3000/en/forgot-password"
if [ "$WEB_PORT" = "3000" ]; then
  curl -s -X DELETE "http://127.0.0.1:54324/api/v1/search?query=to:%22${PREFIX}%22" >/dev/null
  sleep 1.2
  python3 $T/post_forgot.py "$KNOWN" --host localhost:3000 --connect 127.0.0.1:3000 --json \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print('   status',d['status'],'answer',d['answer'])"
  OUT=$(decoded_redirect); echo "$OUT"
  if echo "$OUT" | grep -q "DECODED redirect_to: http://localhost:3000/en/auth/recovery?sb_flow_id="; then
    ok "W2-web redirect_to starts with http://localhost:3000/en/auth/recovery?sb_flow_id="
  else
    bad "W2-web the page's localhost:3000 request did not keep its redirect"
  fi
  echo "   (with part B on the branch: follow the link in the same cookie jar; it should end on /en/reset-password. Part B is T092.)"
else
  skip "W2-web needs WEB_PORT=3000 (the allow-list admits only localhost:3000); this run used $WEB_PORT"
fi

echo "== W3. the A2 check on 127.0.0.1:$WEB_PORT (regression)"
sleep 1.2
curl -s -X DELETE "http://127.0.0.1:54324/api/v1/search?query=to:%22${PREFIX}%22" >/dev/null
python3 $T/post_forgot.py "$KNOWN" --json \
  --host "127.0.0.1:$WEB_PORT" --connect "127.0.0.1:$WEB_PORT" \
  --path /en/forgot-password | python3 -c "import json,sys; d=json.load(sys.stdin); print('   status',d['status'],'answer',d['answer'])"
OUT=$(decoded_redirect); echo "$OUT"
if echo "$OUT" | grep -q "DECODED redirect_to: http://127.0.0.1:$WEB_PORT/en/auth/recovery?sb_flow_id="; then
  ok "W3 127.0.0.1 redirect_to kept (Auth's loopback rule, no allow-list entry needed)"
else
  bad "W3 127.0.0.1 regression"
fi

echo "== W5. a userinfo redirect to a non-loopback host must NOT be accepted"
echo "   redirect_to=http://localhost:1@0xc0000201/x (0xc0000201 is 192.0.2.1, a documentation address)"
direct_recover "http%3A%2F%2Flocalhost%3A1%400xc0000201%2Fx"
OUT=$(decoded_redirect); echo "$OUT"
if echo "$OUT" | grep -q "DECODED redirect_to: http://127.0.0.1:3000$" && ! echo "$OUT" | grep -q "0xc0000201"; then
  ok "W5 Auth fell back to site_url (http://127.0.0.1:3000); 0xc0000201 is not in the link"
else
  bad "W5 the userinfo redirect was accepted or the answer is missing. A glob with a wildcard in the host or port slot would do this: check additional_redirect_urls"
fi

cleanup
echo "RESULT: $PASS passed, $FAIL failed, $SKIP skipped"
[ "$FAIL" -eq 0 ]
