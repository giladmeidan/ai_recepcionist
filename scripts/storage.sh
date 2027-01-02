#!/bin/sh
# The local file server for documents (T378): an S3 server of our own, Versity S3 Gateway, beside the
# Supabase stack. Sourced by scripts/stack.sh (up, status, down) and by scripts/ci-images.sh (the image
# names). Sourcing it does nothing: variables and functions only.   POSIX sh (macOS default), bash 3.2.
#
#   container  aibos_storage_<project_id>, on 127.0.0.1 only, two named volumes (files, users), so
#              removing the container keeps both
#   keys       $SECRETS_DIR/storage-<project_id>.env (mode 600, made once, masked): the server's root,
#              the API's pair (may only write) and the worker's pair (may only read and delete)
#   bucket     made with its policy and its cross-origin rule by `curl --aws-sigv4`; the config, with the
#              key, goes to curl on its standard input, never on a command line
#   image      scripts/storage-images.txt, by digest
#
# A problem here is recorded, never fatal: Supabase is set up as before and `make up` and `make status`
# end unhealthy with the `files` line saying why.
#
# What this file takes from stack.sh: PROJECT_ID, SECRETS_DIR, TMP, GEN_TMP, ENV_FILE, fail, run_to,
# mask, rand_hex, file_mode, put_env_value, line_ok, line_fail.

STORAGE_IMAGES_FILE=scripts/storage-images.txt
STORAGE_PORT=$((54328 + ${STACK_OFFSET:-0})) # STACK_OFFSET: 0 on the main stack (scripts/stacks.txt, T391)
STORAGE_REGION=us-east-1 # what the server and the signature use; it refuses to make a bucket in an invented one
STORAGE_BUCKET=documents
# The oldest curl that signs these requests as the server expects: 7.75 to 7.85 are refused (403), 7.86, 8.1.2
# and 8.7.1 work (tried 2027-01-01, curlimages/curl). Apple's sources give macOS 13.0 curl 7.84, 14 and later 8.1.2+.
STORAGE_CURL_MIN="7 86"
STORAGE_KEY_NAMES="STORAGE_ROOT_KEY_ID STORAGE_ROOT_KEY_SECRET STORAGE_UPLOAD_KEY_ID STORAGE_UPLOAD_KEY_SECRET STORAGE_READ_KEY_ID STORAGE_READ_KEY_SECRET"
STORAGE_PROBLEM="" # why `up` could not set the server up
STORAGE_BAD=""     # set by the health report when the `files` line is FAIL

storage_url() { printf 'http://127.0.0.1:%s' "$STORAGE_PORT"; }
storage_container() { printf 'aibos_storage_%s' "$PROJECT_ID"; }
storage_key_file() { printf '%s/storage-%s.env' "$SECRETS_DIR" "$PROJECT_ID"; }

# ---------------------------------------------------------------------------------------------
# The images (scripts/storage-images.txt; `local` is the one `make up` runs)

storage_image_names() { sed -n 's/^\([a-z][a-z0-9_-]*\) .*/\1/p' "$STORAGE_IMAGES_FILE"; }

# storage_image_refs NAME: its references, in the order to try.
storage_image_refs() { awk -v n="$1" '$1 == n { for (i = 2; i <= NF; i++) print $i }' "$STORAGE_IMAGES_FILE"; }

# The local tag of a reference by digest. `docker save` and `docker load` do not keep a digest on every
# Docker, so CI's image cache saves and restores the image under this tag (scripts/ci-images.sh).
storage_image_tag() { printf 'aibos-storage-image:sha256-%s' "${1##*@sha256:}"; }

# The digest in a reference or in that tag: the same image under any of its names.
storage_image_digest() {
  _d=${1##*@sha256:}
  printf '%s' "${_d##*:sha256-}"
}

# Prints what to run for NAME when this computer already has it: a reference by digest, else the tag.
storage_image_present() {
  _refs=$(storage_image_refs "$1")
  [ -n "$_refs" ] || return 1
  for _r in $_refs; do
    if docker image inspect "$_r" >/dev/null 2>&1; then
      printf '%s\n' "$_r"
      return 0
    fi
  done
  for _r in $_refs; do
    _tag=$(storage_image_tag "$_r")
    if docker image inspect "$_tag" >/dev/null 2>&1; then
      printf '%s\n' "$_tag"
      return 0
    fi
  done
  return 1
}

# Downloads NAME from the first of its references that answers, and prints that reference.
# "$@" after NAME is how to run a docker command here (a time limit, where there is one).
storage_image_pull() {
  _name=$1
  shift
  for _r in $(storage_image_refs "$_name"); do
    if "$@" docker pull -q "$_r" >"$TMP/storage-pull" 2>&1; then
      printf '%s\n' "$_r"
      return 0
    fi
  done
  return 1
}

# ---------------------------------------------------------------------------------------------
# Keys

storage_val() { _sf=$(storage_key_file) && [ -f "$_sf" ] && sed -n "s/^$1=//p" "$_sf" | head -1; }

# Prints what is wrong with the key file (nothing when it is fine). Read-only.
storage_keys_problem() {
  [ -n "$SECRETS_DIR" ] || { echo "HOME is not set, so there is nowhere to keep the keys"; return; }
  if [ -L "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is a symlink"; return; fi
  if [ -d "$SECRETS_DIR" ] && [ ! -O "$SECRETS_DIR" ]; then echo "$SECRETS_DIR is not owned by you"; return; fi
  _f=$(storage_key_file)
  if [ -L "$_f" ]; then echo "$_f is a symlink"; return; fi
  if [ ! -e "$_f" ]; then echo "$_f is missing"; return; fi
  [ -f "$_f" ] || { echo "$_f is not a regular file"; return; }
  [ -O "$_f" ] || { echo "$_f is not owned by you"; return; }
  for _k in $STORAGE_KEY_NAMES; do
    case $_k in
      *_ID) _re='^[A-Za-z0-9]{3,64}$' ;;
      *) _re='^[A-Za-z0-9]{32,128}$' ;;
    esac
    _v=$(storage_val "$_k")
    if [ -z "$_v" ]; then echo "$_f has no value for $_k"; return; fi
    printf '%s\n' "$_v" | grep -Eq "$_re" || { echo "$_f has a malformed $_k"; return; }
  done
}

# Every key and key id into mask.sed (letters and digits: nothing in them means anything to sed).
storage_mask_keys() {
  [ -z "$(storage_keys_problem)" ] || return 0
  for _k in $STORAGE_KEY_NAMES; do printf 's/%s/.../g\n' "$(storage_val "$_k")"; done >>"$TMP/mask.sed"
}

# up only, under the lock, after ensure_secrets (the directory exists). Creates the file when it is
# missing; never touches one that exists, except to tighten its mode.
storage_ensure_keys() {
  _f=$(storage_key_file)
  if [ ! -e "$_f" ] && [ ! -L "$_f" ]; then
    GEN_TMP=$(umask 077 && mktemp "$SECRETS_DIR/.gen.XXXXXX") || fail "could not write in $SECRETS_DIR."
    for _k in ROOT UPLOAD READ; do
      printf 'STORAGE_%s_KEY_ID=aibos%s%s\n' "$_k" "$(printf '%s' "$_k" | tr 'A-Z' 'a-z')" "$(rand_hex 8)"
      printf 'STORAGE_%s_KEY_SECRET=%s\n' "$_k" "$(rand_hex 32)"
    done >"$GEN_TMP" && mv "$GEN_TMP" "$_f" || fail "could not create $_f."
    GEN_TMP=""
    echo "  note  created $_f (mode 600)"
  fi
  STORAGE_PROBLEM=$(storage_keys_problem)
  if [ -n "$STORAGE_PROBLEM" ]; then
    STORAGE_PROBLEM="$STORAGE_PROBLEM: restore it from a backup, or delete it and run make up (new keys; stored files are kept)"
    return 1
  fi
  if [ "$(file_mode "$_f")" != 600 ]; then
    chmod 600 "$_f" || fail "could not tighten the mode of $_f."
    echo "  note  tightened the mode of $_f"
  fi
  storage_mask_keys
}

# ---------------------------------------------------------------------------------------------
# Requests

# Prints what is wrong with this computer's tools (nothing when they will do). Read-only.
storage_tools_problem() {
  for _t in curl openssl od; do
    command -v "$_t" >/dev/null 2>&1 || { echo "'$_t' was not found on PATH; the file server needs it"; return; }
  done
  _v=$(curl -q --version 2>/dev/null | sed -n '1s/^curl \([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1 \2/p')
  _have_major=${_v% *}
  _have_minor=${_v#* }
  _min_major=${STORAGE_CURL_MIN% *}
  _min_minor=${STORAGE_CURL_MIN#* }
  if [ -z "$_v" ] || [ "$_have_major" -lt "$_min_major" ] ||
    { [ "$_have_major" -eq "$_min_major" ] && [ "$_have_minor" -lt "$_min_minor" ]; }; then
    echo "curl ${_have_major:-?}.${_have_minor:-?} is too old for the file server: it needs curl $_min_major.$_min_minor or newer (--aws-sigv4). On macOS: brew install curl, and put it first on PATH"
  fi
}

# storage_request root|upload|read METHOD PATH [BODYFILE [HEADER]] -> prints the HTTP status ("000" when
# nothing answers); the answer is left in $TMP/storage-body. The key reaches curl on standard input.
storage_request() {
  _who=$(printf '%s' "$1" | tr 'a-z' 'A-Z')
  _body=${4:-}
  # Signed with the body's hash, sent as a header too: every curl version then signs the same thing.
  _hash=$(openssl dgst -sha256 -binary <"${_body:-/dev/null}" | od -An -v -tx1 | tr -d ' \n')
  : >"$TMP/storage-body"
  {
    printf 'aws-sigv4 = "aws:amz:%s:s3"\n' "$STORAGE_REGION"
    printf 'user = "%s:%s"\n' "$(storage_val "STORAGE_${_who}_KEY_ID")" "$(storage_val "STORAGE_${_who}_KEY_SECRET")"
    printf 'url = "%s%s"\n' "$(storage_url)" "$3"
    printf 'request = "%s"\n' "$2"
    printf 'header = "x-amz-content-sha256: %s"\n' "$_hash"
    [ -z "$_body" ] || printf 'data-binary = "@%s"\n' "$_body"
    [ -z "${5:-}" ] || printf 'header = "%s"\n' "$5"
  } | curl -q -sS -K - --noproxy 127.0.0.1 --max-time 10 -o "$TMP/storage-body" -w '%{http_code}' 2>/dev/null
}

# The S3 error code of the last answer, for a message. Never the answer itself: it can name a key.
storage_error_code() { sed -n 's/.*<Code>\([A-Za-z0-9]*\)<\/Code>.*/\1/p' "$TMP/storage-body" | head -1; }

# The API's pair may only write; the worker's only read and delete.
storage_policy() {
  _arn="arn:aws:s3:::$STORAGE_BUCKET/*"
  printf '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":["%s"]},"Action":["s3:PutObject"],"Resource":["%s"]},{"Effect":"Allow","Principal":{"AWS":["%s"]},"Action":["s3:GetObject","s3:DeleteObject"],"Resource":["%s"]}]}' \
    "$(storage_val STORAGE_UPLOAD_KEY_ID)" "$_arn" "$(storage_val STORAGE_READ_KEY_ID)" "$_arn"
}

# The browser may PUT from the app on this computer, on any port (`make start`, `make e2e`).
storage_cors() {
  printf '<CORSConfiguration><CORSRule><AllowedOrigin>http://127.0.0.1:*</AllowedOrigin><AllowedOrigin>http://localhost:*</AllowedOrigin><AllowedMethod>PUT</AllowedMethod><AllowedHeader>content-type</AllowedHeader><AllowedHeader>if-none-match</AllowedHeader></CORSRule></CORSConfiguration>'
}

# Prints the status of the browser's question before an upload from the app's origin.
storage_preflight() {
  curl -q -s --noproxy 127.0.0.1 --max-time 5 -o /dev/null -w '%{http_code}' -X OPTIONS \
    -H 'Origin: http://127.0.0.1:3000' -H 'Access-Control-Request-Method: PUT' \
    -H 'Access-Control-Request-Headers: content-type,if-none-match' "$(storage_url)/$STORAGE_BUCKET/probe" 2>/dev/null
}

# ---------------------------------------------------------------------------------------------
# The server

storage_running() { [ "$(docker inspect --type container "$(storage_container)" --format '{{.State.Running}}' 2>/dev/null)" = true ]; }

# "<host ip>:<host port>" of every published port of the container, as it was made.
storage_bindings() {
  docker inspect --type container "$(storage_container)" \
    --format '{{range $p, $l := .HostConfig.PortBindings}}{{range $l}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}' 2>/dev/null
}

# storage_run IMAGE. The root key goes in through docker's environment, never its command line.
# --quiet: the server's request log would hold signed addresses.
storage_run() {
  _name=$(storage_container)
  (
    ROOT_ACCESS_KEY_ID=$(storage_val STORAGE_ROOT_KEY_ID)
    ROOT_SECRET_ACCESS_KEY=$(storage_val STORAGE_ROOT_KEY_SECRET)
    export ROOT_ACCESS_KEY_ID ROOT_SECRET_ACCESS_KEY
    exec docker run -d --name "$_name" --restart unless-stopped \
      -p "127.0.0.1:$STORAGE_PORT:7070" -e ROOT_ACCESS_KEY_ID -e ROOT_SECRET_ACCESS_KEY \
      -v "${_name}_data:/data" -v "${_name}_iam:/iam" \
      "$1" --quiet --region "$STORAGE_REGION" --iam-dir /iam posix /data
  ) >"$TMP/storage-run" 2>&1 && return 0
  if grep -Eq 'port is already allocated|address already in use' "$TMP/storage-run"; then
    STORAGE_PROBLEM="port $STORAGE_PORT is already in use by another program: free it, then run: make up"
  else
    STORAGE_PROBLEM="could not start the container $_name: $(mask <"$TMP/storage-run" | grep -i error | head -n 1 | cut -c1-300)"
  fi
  docker rm -f "$_name" >/dev/null 2>&1 # a container that never started would be in the way of the next run
  return 1
}

# Waits until the server answers anything at all.
storage_wait() {
  _i=0
  while [ "$_i" -lt 60 ]; do
    _c=$(curl -q -s --noproxy 127.0.0.1 --max-time 2 -o /dev/null -w '%{http_code}' "$(storage_url)/" 2>/dev/null)
    [ "$_c" = 000 ] || [ -z "$_c" ] || return 0
    storage_running || break
    sleep 0.5
    _i=$((_i + 1))
  done
  STORAGE_PROBLEM="the container $(storage_container) does not answer on $(storage_url); see: docker logs $(storage_container)"
  return 1
}

# storage_timed SECONDS command...: run_to, with the command's output left on standard output.
storage_timed() {
  _secs=$1
  shift
  run_to "$_secs" "$TMP/storage-timed" "$@"
  _code=$?
  cat "$TMP/storage-timed"
  return "$_code"
}

# Leaves a server running with this machine's keys. Removing a container keeps its volumes.
storage_start_server() {
  _name=$(storage_container)
  if ! _image=$(storage_image_present local); then
    echo "  note  downloading the file server's image (about 125 MB, once)"
    if ! _image=$(storage_image_pull local storage_timed 600); then
      STORAGE_PROBLEM="could not download the image named in $STORAGE_IMAGES_FILE: $(grep . "$TMP/storage-pull" 2>/dev/null | tail -n 1 | cut -c1-200)"
      return 1
    fi
  fi
  # A container made from another image (a new digest in the list) or on another address is replaced.
  if docker inspect --type container "$_name" >/dev/null 2>&1; then
    _made_of=$(docker inspect --type container "$_name" --format '{{.Config.Image}}' 2>/dev/null)
    if [ "$(storage_image_digest "$_made_of")" != "$(storage_image_digest "$_image")" ] ||
      [ "$(storage_bindings)" != "127.0.0.1:$STORAGE_PORT " ]; then
      docker rm -f "$_name" >/dev/null 2>&1
    elif ! storage_running; then
      docker start "$_name" >/dev/null 2>&1 || docker rm -f "$_name" >/dev/null 2>&1
    fi
  fi
  if ! docker inspect --type container "$_name" >/dev/null 2>&1; then
    storage_run "$_image" || return 1
    echo "  note  started the file server ($_name) on $(storage_url)"
  fi
  storage_wait || return 1
  # A server started with another root key (the key file was made anew) refuses this one.
  if [ "$(storage_request root GET /)" = 403 ]; then
    docker rm -f "$_name" >/dev/null 2>&1
    storage_run "$_image" || return 1
    storage_wait || return 1
  fi
}

# storage_expect "what" "ok codes" root|upload|read METHOD PATH [BODYFILE [HEADER]]
storage_expect() {
  _what=$1
  _codes=$2
  shift 2
  _got=$(storage_request "$@")
  case " $_codes " in *" $_got "*) return 0 ;; esac
  STORAGE_PROBLEM="could not $_what: HTTP $_got $(storage_error_code)"
  return 1
}

# The bucket, the two users, what each may do and the cross-origin rule. Safe to repeat.
storage_configure() {
  storage_expect "make the bucket" "200 409" root PUT "/$STORAGE_BUCKET" || return 1
  for _u in UPLOAD READ; do
    _id=$(storage_val "STORAGE_${_u}_KEY_ID")
    _secret=$(storage_val "STORAGE_${_u}_KEY_SECRET")
    printf '<Account><Access>%s</Access><Secret>%s</Secret><Role>user</Role></Account>' "$_id" "$_secret" >"$TMP/storage-user"
    _got=$(storage_request root PATCH /create-user "$TMP/storage-user")
    if [ "$_got" = 409 ]; then
      printf '<MutableProps><Secret>%s</Secret><Role>user</Role></MutableProps>' "$_secret" >"$TMP/storage-user"
      _got=$(storage_request root PATCH "/update-user?access=$_id" "$TMP/storage-user")
    fi
    rm -f "$TMP/storage-user"
    case $_got in
      200 | 201) ;;
      *) STORAGE_PROBLEM="could not make a user of the file server: HTTP $_got $(storage_error_code)"; return 1 ;;
    esac
  done
  storage_policy >"$TMP/storage-policy"
  storage_expect "set the bucket's policy" "200 204" root PUT "/$STORAGE_BUCKET?policy=" "$TMP/storage-policy" || return 1
  storage_cors >"$TMP/storage-cors"
  _md5=$(openssl dgst -md5 -binary <"$TMP/storage-cors" | openssl base64)
  storage_expect "set the cross-origin rule" "200 204" root PUT "/$STORAGE_BUCKET?cors=" "$TMP/storage-cors" "Content-MD5: $_md5" || return 1
}

# ---------------------------------------------------------------------------------------------
# What stack.sh calls

# up, under the lock. Never fails the script: STORAGE_PROBLEM says what went wrong.
storage_up() {
  STORAGE_PROBLEM=$(storage_tools_problem)
  [ -z "$STORAGE_PROBLEM" ] || return 0
  storage_ensure_keys || return 0
  storage_start_server || return 0
  storage_configure || return 0
}

# Prints what is wrong with the running server (nothing when it is fine). Reads only.
storage_check() {
  _p=$(storage_tools_problem)
  [ -z "$_p" ] || { echo "$_p"; return; }
  _p=$(storage_keys_problem)
  [ -z "$_p" ] || { echo "$_p: run make up"; return; }
  storage_running || { echo "container $(storage_container) is not running: run make up"; return; }
  [ "$(storage_bindings)" = "127.0.0.1:$STORAGE_PORT " ] ||
    { echo "container $(storage_container) is not published on 127.0.0.1:$STORAGE_PORT only: run make up"; return; }
  # A file that is not there: the worker's pair is told so (404), the API's pair may not even ask (403).
  _c=$(storage_request read GET "/$STORAGE_BUCKET/.stack-probe")
  [ "$_c" = 404 ] && [ "$(storage_error_code)" = NoSuchKey ] ||
    { echo "the reading key: HTTP $_c $(storage_error_code), expected 404 NoSuchKey: run make up"; return; }
  _c=$(storage_request upload GET "/$STORAGE_BUCKET/.stack-probe")
  [ "$_c" = 403 ] && [ "$(storage_error_code)" = AccessDenied ] ||
    { echo "the upload key: HTTP $_c $(storage_error_code), expected 403 AccessDenied: run make up"; return; }
  _c=$(storage_request root GET "/$STORAGE_BUCKET?policy=")
  [ "$_c" = 200 ] && [ "$(cat "$TMP/storage-body")" = "$(storage_policy)" ] ||
    { echo "the bucket's policy is not the one make up sets (HTTP $_c): run make up"; return; }
  _c=$(storage_preflight)
  [ "$_c" = 200 ] || echo "the bucket does not accept an upload from the app's origin (HTTP $_c): run make up"
}

# The `files` line of the health report.
storage_line() {
  STORAGE_BAD=""
  [ ! -f "$TMP/mask.sed" ] || storage_mask_keys
  _why=${STORAGE_PROBLEM:-$(storage_check)}
  if [ -z "$_why" ]; then
    printf '  ok    %-9s %-46s %s\n' files "$(storage_url)" "S3 server: bucket, upload and read keys, upload from the app"
  else
    printf '  FAIL  %-9s %-46s %s\n' files "$(storage_url)" "$_why"
    STORAGE_BAD=1
  fi
}

# The settings into .env, after sync_env. The root key is not one of them.
storage_write_env() {
  [ -z "$STORAGE_PROBLEM" ] || return 0
  put_env_value STORAGE_ENDPOINT_URL "$(storage_url)" files-env
  put_env_value STORAGE_REGION "$STORAGE_REGION" files-env
  put_env_value STORAGE_BUCKET "$STORAGE_BUCKET" files-env
  for _k in STORAGE_UPLOAD_KEY_ID STORAGE_UPLOAD_KEY_SECRET STORAGE_READ_KEY_ID STORAGE_READ_KEY_SECRET; do
    put_env_value "$_k" "$(storage_val "$_k")" files-env
  done
}

# Stops and removes the container; the two volumes (files and users) are kept.
storage_down() {
  _name=$(storage_container)
  docker inspect --type container "$_name" >/dev/null 2>&1 || return 0
  docker stop "$_name" >/dev/null 2>&1
  docker rm -f "$_name" >/dev/null 2>&1 || return 1
  echo "Stopped the file server ($_name); its files are kept."
}
