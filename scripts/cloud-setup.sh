#!/bin/sh
# Prepares a Claude Code cloud machine for this repository (T336): the tools at the versions the repository pins,
# Docker, and the images of the local stack. Never for a laptop or CI. Guide: docs/runbooks/cloud-sessions.md.
#
#   sh scripts/cloud-setup.sh            in a cloud session (CLAUDE_CODE_REMOTE=true)
#   sh scripts/cloud-setup.sh --cloud    in the environment's setup script, where that variable may be missing
#
# Safe to run twice. Run it again at the start of a session: the machine keeps files, not a running Docker nor the
# reserved ports. What it could not do is a `FAIL` line and the exit code is still 0, because a setup script that
# fails stops the session from starting. Only a refusal to run (not a cloud machine) exits 1.
# It ends within BUDGET seconds and some: a setup script over about 5 minutes is not kept for later sessions, and one
# that hangs stops the session too. So the parts run side by side, and what may wait for something runs in `limited`.
#
# Every version comes from the file that pins it: uv from pyproject.toml, pnpm from package.json, Node from .nvmrc,
# gitleaks and its SHA-256 from .github/workflows/ci.yml, the S3 servers' images from scripts/storage-images.txt.

# The stack's images: the name the Supabase CLI runs, then the same image on Docker Hub, by digest. public.ecr.aws
# refuses pulls from cloud machines. test_cloud_setup.py fails when a new CLI wants other images than these.
IMAGES='
public.ecr.aws/supabase/postgres:17.12.0.002 supabase/postgres@sha256:3049c3a081fcc259894ee962edbe2331901fbf7eb0e46c2930c61649a5a7b64a
public.ecr.aws/supabase/storage-api:v1.98.8 supabase/storage-api@sha256:18db24f029e090511c6f48f5b2b28a84feca19eabd30c22f303199f5951fe821
public.ecr.aws/supabase/gotrue:v2.198.0 supabase/gotrue@sha256:5e9ee59d7406d21412b35e6b524a1f2004ff518a0b49fa3cc08dee75811af09d
public.ecr.aws/supabase/kong:2.8.1 kong@sha256:e21b0b793879ab96720ed4188f9441260273f4bf775bcbff8d435e019ffb759a
public.ecr.aws/supabase/mailpit:v1.31.3 axllent/mailpit@sha256:13de4ffbd28f3089be6dff32afbc8210edb5a593d738fa877ae7272cc73aeb67
'
STORAGE_IMAGES=scripts/storage-images.txt # the S3 servers of `make up` and of the tests (T378)
STACK_PORTS=54320-54329,56320-56329 # as in ci.yml, "Reserve the stack's ports", and the second stack's (T391)
BUDGET=240
START=$(date +%s)

if [ "${CLAUDE_CODE_REMOTE:-}" != true ] && [ "${1:-}" != --cloud ]; then
  echo "cloud-setup: this is not a Claude Code cloud machine; nothing was done (in an environment's setup script, pass --cloud)" >&2
  exit 1
fi
if [ "$(uname -s)-$(uname -m)" != Linux-x86_64 ] || [ "$(id -u)" != 0 ]; then
  echo "cloud-setup: needs root on Linux x86_64, as a cloud machine has; nothing was done" >&2
  exit 1
fi
cd "$(dirname "$0")/.." || exit 1

BIN=$HOME/.local/bin # early on a cloud session's PATH, before the machine's own Node 22
PATH=$BIN:$PATH
export PATH
if ! TMP=$(mktemp -d) || ! mkdir -p "$BIN"; then
  echo "  FAIL  disk      cannot write a temporary folder or $BIN"
  echo "CLOUD SETUP: 1 problem(s), see the FAIL lines"
  exit 0
fi
trap 'rm -rf "$TMP"' EXIT

ok() { printf '  ok    %-9s %s\n' "$1" "$2"; }
bad() { printf '  FAIL  %-9s %s\n' "$1" "$2"; }
last_line() { grep . "$1" 2>/dev/null | tail -n 1 | cut -c1-300; }

# limited SECONDS COMMAND...: stops the command after that time, or sooner when the whole script is out of time.
limited() {
  most=$1
  shift
  left=$((START + BUDGET - $(date +%s)))
  [ "$left" -ge 1 ] || left=1
  [ "$left" -le "$most" ] || left=$most
  timeout -k 3 "$left" "$@"
  code=$?
  case $code in 124 | 137) echo "no answer in $left s: $1 ${2:-}" >&2 ;; esac
  return "$code"
}

setup_node() {
  major=$(cat .nvmrc)
  from=/opt/node$major/bin
  if [ ! -x "$from/node" ]; then
    bad node "$from/node is not on this machine"
    return
  fi
  for tool in node npm npx; do ln -sf "$from/$tool" "$BIN/$tool"; done
  have=$(limited 20 node --version 2>/dev/null)
  case $have in
    "v$major".*) ok node "$have" ;;
    *) bad node "wanted $major, have ${have:-one that does not run}" ;;
  esac
}

setup_pnpm() {
  want=$(sed -n 's/.*"packageManager": "pnpm@\([0-9.]*\)".*/\1/p' package.json)
  if [ "$(cd / && limited 20 pnpm --version 2>/dev/null)" != "$want" ]; then
    limited 90 npm install -g --prefix "$HOME/.local" "pnpm@$want" >"$TMP/pnpm" 2>&1
  fi
  have=$(cd / && limited 20 pnpm --version 2>/dev/null)
  if [ -n "$want" ] && [ "$have" = "$want" ]; then ok pnpm "$have"; else bad pnpm "wanted ${want:-an exact pin}, have ${have:-none}: $(last_line "$TMP/pnpm")"; fi
}

# From PyPI: astral.sh is blocked here. Runs outside the repository, where uv does not check its own pin.
setup_uv() {
  want=$(sed -n 's/^required-version = "==\([0-9.]*\)"$/\1/p' pyproject.toml)
  have=$(cd / && limited 20 uv --version 2>/dev/null | cut -d' ' -f2)
  if [ -n "$want" ] && [ "$have" != "$want" ]; then
    (cd / && limited 90 uv tool install --force "uv==$want") >"$TMP/uv" 2>&1
    have=$(cd / && limited 20 uv --version 2>/dev/null | cut -d' ' -f2)
  fi
  if [ -n "$want" ] && [ "$have" = "$want" ]; then ok uv "$have"; else bad uv "wanted ${want:-an exact pin}, have ${have:-none}: $(last_line "$TMP/uv")"; fi
}

setup_gitleaks() {
  want=$(sed -n 's/^ *GITLEAKS_VERSION: //p' .github/workflows/ci.yml)
  sum=$(sed -n 's/^ *GITLEAKS_SHA256: //p' .github/workflows/ci.yml)
  if [ "$(limited 20 gitleaks version 2>/dev/null)" != "$want" ]; then
    if ! limited 90 curl -fsSL -o "$TMP/gitleaks.tar.gz" \
      "https://github.com/gitleaks/gitleaks/releases/download/v$want/gitleaks_${want}_linux_x64.tar.gz" 2>"$TMP/gitleaks"; then
      bad gitleaks "download failed: $(last_line "$TMP/gitleaks")"
      return
    fi
    if ! echo "$sum  $TMP/gitleaks.tar.gz" | sha256sum -c - >/dev/null 2>&1; then
      bad gitleaks "the download does not have the SHA-256 in ci.yml; not installed"
      return
    fi
    tar -xzf "$TMP/gitleaks.tar.gz" -C "$BIN" gitleaks
  fi
  if [ "$(limited 20 gitleaks version 2>/dev/null)" = "$want" ]; then ok gitleaks "$want"; else bad gitleaks "version $want does not run"; fi
}

# Linux may give one of the stack's ports to an outgoing connection (T335). A kernel setting: gone with the machine.
reserve_ports() {
  file=/proc/sys/net/ipv4/ip_local_reserved_ports
  reserved=$(cat "$file")
  case ",$reserved," in
    *",$STACK_PORTS,"*) ;;
    *) echo "${reserved:+$reserved,}$STACK_PORTS" >"$file" 2>/dev/null ;;
  esac
  case ",$(cat "$file")," in
    *",$STACK_PORTS,"*) ok ports "$STACK_PORTS reserved" ;;
    *) bad ports "could not reserve $STACK_PORTS; make up may say 'address already in use'" ;;
  esac
}

docker_answers() { limited 10 docker info >/dev/null 2>&1; }

start_docker() {
  if ! docker_answers; then
    # A kept disk can bring back the last session's pid file, and Docker does not start while it names a live process.
    pgrep -x dockerd >/dev/null 2>&1 || rm -f /var/run/docker.pid
    # setsid, so Docker outlives this script; the subshell keeps it out of every `wait`.
    (setsid nohup dockerd >/var/log/dockerd.log 2>&1 </dev/null &)
    until=$(($(date +%s) + 40))
    while ! docker_answers && [ "$(date +%s)" -lt "$until" ]; do sleep 1; done
  fi
  if docker_answers; then
    ok docker "$(limited 10 docker version --format '{{.Server.Version}}')"
  else
    bad docker "not running after 40 s: $(last_line /var/log/dockerd.log)"
    return 1
  fi
}

pull_images() {
  n=0
  while read -r name source; do
    [ -n "$name" ] || continue
    n=$((n + 1))
    (
      limited 10 docker image inspect "$name" >/dev/null 2>&1 ||
        { limited 200 docker pull -q "$source" && limited 10 docker tag "$source" "$name"; } >"$TMP/image$n" 2>&1
    ) &
  done <<LIST
$IMAGES
LIST
  # By digest, each from the first of its sources that answers.
  while read -r name sources; do
    case $name in '' | '#'*) continue ;; esac
    (
      for source in $sources; do
        limited 10 docker image inspect "$source" >/dev/null 2>&1 && exit 0
      done
      for source in $sources; do
        limited 100 docker pull -q "$source" >"$TMP/storage-$name" 2>&1 && exit 0
      done
    ) &
  done <"$STORAGE_IMAGES"
  wait
  n=0
  while read -r name source; do
    [ -n "$name" ] || continue
    n=$((n + 1))
    if limited 10 docker image inspect "$name" >/dev/null 2>&1; then
      ok image "$name"
    else
      bad image "$name: $(last_line "$TMP/image$n")"
    fi
  done <<LIST
$IMAGES
LIST
  while read -r name sources; do
    case $name in '' | '#'*) continue ;; esac
    found=
    for source in $sources; do
      limited 10 docker image inspect "$source" >/dev/null 2>&1 && found=$source && break
    done
    if [ -n "$found" ]; then
      ok image "$found"
    else
      bad image "$name (S3 server): $(last_line "$TMP/storage-$name")"
    fi
  done <"$STORAGE_IMAGES"
}

javascript() {
  setup_node
  setup_pnpm
}
containers() {
  reserve_ports
  if start_docker; then pull_images; else echo "  note  the images were not pulled"; fi
}

javascript >"$TMP/1.out" 2>&1 &
setup_uv >"$TMP/2.out" 2>&1 &
setup_gitleaks >"$TMP/3.out" 2>&1 &
containers >"$TMP/4.out" 2>&1 &
wait
cat "$TMP"/?.out

# Ready means that everything said `ok`, not that nothing said FAIL: node, pnpm, uv, gitleaks, ports, Docker, the images.
wanted=$((6 + $(echo "$IMAGES" | grep -c sha256) + $(grep -c '^[a-z]' "$STORAGE_IMAGES")))
good=$(cat "$TMP"/?.out | grep -c '^  ok ')
if [ "$good" -eq "$wanted" ]; then echo "CLOUD SETUP: ready"; else echo "CLOUD SETUP: $((wanted - good)) problem(s), see the FAIL lines"; fi
exit 0
