#!/bin/bash
# T029 A10: the restart window. Run it AFTER the orchestrator has restarted the Supabase stack
# (`make down && make up`), from the repo root of the T029 branch, with Node 24 (`nvm use`).
# Takes under 5 minutes. It starts its own web app on 127.0.0.1:3029 and stops it at the end.
# Needs: Docker (the stack containers), python3, curl. Prints no token, cookie value or key.
set -u
cd "$(git rev-parse --show-toplevel)"
T=tasks/evidence/T029/tools
RUN="w$(date +%H%M%S)"
KNOWN="t029-$RUN-known@example.com"
PASS=0; FAIL=0
ok()   { echo "PASS  $1"; PASS=$((PASS+1)); }
bad()  { echo "FAIL  $1"; FAIL=$((FAIL+1)); }

echo "== W4. make status shows every service ok"
if make status 2>&1 | tee /tmp/t029-status.txt | tail -3; grep -q "STACK: up" /tmp/t029-status.txt && ! grep -qE "^\s*(FAIL|fail|down)\b" /tmp/t029-status.txt; then ok "W4 make status: STACK: up"; else bad "W4 make status"; fi

echo "== W1. GOTRUE_URI_ALLOW_LIST has both entries"
LIST=$(docker exec supabase_auth_ai_recepcionist printenv GOTRUE_URI_ALLOW_LIST)
echo "GOTRUE_URI_ALLOW_LIST=$LIST"
if [[ "$LIST" == *"http://127.0.0.1:*/**"* && "$LIST" == *"http://localhost:*/**"* ]]; then ok "W1 both entries present"; else bad "W1 allow-list"; fi

echo "== start the web app on 3029 (build first if .next is missing)"
[ -d apps/web/.next ] || pnpm --filter @aibos/web build >/dev/null 2>&1
( cd apps/web && NEXT_TELEMETRY_DISABLED=1 nohup npx next start -H 127.0.0.1 -p 3029 > /tmp/t029-web3029.log 2>&1 & )
for i in $(seq 1 30); do curl -s -o /dev/null http://127.0.0.1:3029/en/forgot-password && break; sleep 1; done

echo "== make a test user ($KNOWN)"
bash $T/mkuser.sh "$KNOWN" 'Old-pass-a10-AAA'

echo "== W2. a request from http://localhost:3029/en/forgot-password"
python3 $T/post_forgot.py "$KNOWN" --host localhost:3029 --connect 127.0.0.1:3029 --json | python3 -c "import json,sys; d=json.load(sys.stdin); print('status',d['status'],'answer',d['answer'])"
sleep 1
OUT=$(python3 $T/mailcheck.py "t029-$RUN" --wait 5); echo "$OUT" | grep -E "messages for|DECODED" | sed -E 's/sb_flow_id=[0-9a-f]+/sb_flow_id=<id>/'
if echo "$OUT" | grep -q "DECODED redirect_to: http://localhost:3029/en/auth/recovery?sb_flow_id="; then ok "W2 redirect_to starts with http://localhost:3029/en/auth/recovery?sb_flow_id=";
else bad "W2 localhost redirect. If the localhost:* glob did not match, change the second entry in supabase/config.jsonc to http://localhost:3000/** , record it, and use port 3000 only if it is free"; fi
echo "   (with part B on the branch: follow the link in the same jar; it should end on /en/reset-password. Part B is T092, not built here.)"

echo "== W3. A2 regression on 127.0.0.1"
sleep 2
python3 $T/post_forgot.py "$KNOWN" --json | python3 -c "import json,sys; d=json.load(sys.stdin); print('status',d['status'],'answer',d['answer'])"
sleep 1
python3 $T/mailcheck.py "t029-$RUN" | grep -E "messages for|DECODED" | sed -E 's/sb_flow_id=[0-9a-f]+/sb_flow_id=<id>/'
if python3 $T/mailcheck.py "t029-$RUN" | grep -q "DECODED redirect_to: http://127.0.0.1:3029/en/auth/recovery?sb_flow_id="; then ok "W3 127.0.0.1 redirect_to unchanged"; else bad "W3 127.0.0.1 regression"; fi

echo "== clean up (own prefix only)"
pkill -f "next start -H 127.0.0.1 -p 3029"
docker exec supabase_db_ai_recepcionist psql -U postgres -tAc "delete from auth.users where email like 't029-%'" >/dev/null
curl -s -X DELETE "http://127.0.0.1:54324/api/v1/search?query=to:%22t029-$RUN%22" >/dev/null
echo "users left: $(docker exec supabase_db_ai_recepcionist psql -U postgres -tAc "select count(*) from auth.users where email like 't029-%'")"
echo "RESULT: $PASS passed, $FAIL failed"; [ "$FAIL" -eq 0 ]
