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
#
# Every version comes from the file that pins it: uv from pyproject.toml, pnpm from package.json, Node from .nvmrc,
# gitleaks and its SHA-256 from .github/workflows/ci.yml.

# The stack's images: the name the Supabase CLI runs, then the same image on Docker Hub, by digest. public.ecr.aws
# refuses pulls from cloud machines. test_cloud_setup.py fails when a new CLI wants other images than these.
IMAGES='
public.ecr.aws/supabase/postgres:17.12.0.002 supabase/postgres@sha256:3049c3a081fcc259894ee962edbe2331901fbf7eb0e46c2930c61649a5a7b64a
public.ecr.aws/supabase/storage-api:v1.98.8 supabase/storage-api@sha256:18db24f029e090511c6f48f5b2b28a84feca19eabd30c22f303199f5951fe821
public.ecr.aws/supabase/gotrue:v2.198.0 supabase/gotrue@sha256:5e9ee59d7406d21412b35e6b524a1f2004ff518a0b49fa3cc08dee75811af09d
public.ecr.aws/supabase/kong:2.8.1 kong@sha256:e21b0b793879ab96720ed4188f9441260273f4bf775bcbff8d435e019ffb759a
public.ecr.aws/supabase/mailpit:v1.31.3 axllent/mailpit@sha256:13de4ffbd28f3089be6dff32afbc8210edb5a593d738fa877ae7272cc73aeb67
'
STACK_PORTS=54320-54329 # as in ci.yml, "Reserve the stack's ports"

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
TMP=$(mktemp -d) || exit 0
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$BIN"

problems=0
ok() { printf '  ok    %-9s %s\n' "$1" "$2"; }
bad() {
  printf '  FAIL  %-9s %s\n' "$1" "$2"
  problems=$((problems + 1))
}
last_line() { grep . "$1" | tail -n 1 | cut -c1-300; }

setup_node() {
  major=$(cat .nvmrc)
  from=/opt/node$major/bin
  if [ ! -x "$from/node" ]; then
    bad node "$from/node is not on this machine"
    return
  fi
  for tool in node npm npx; do ln -sf "$from/$tool" "$BIN/$tool"; done
  ok node "$(node --version)"
}

setup_pnpm() {
  want=$(sed -n 's/.*"packageManager": "pnpm@\([0-9.]*\)".*/\1/p' package.json)
  if [ "$(cd / && pnpm --version 2>/dev/null)" != "$want" ]; then
    timeout 60 npm install -g --prefix "$HOME/.local" "pnpm@$want" >"$TMP/pnpm" 2>&1
  fi
  have=$(cd / && pnpm --version 2>/dev/null)
  if [ -n "$want" ] && [ "$have" = "$want" ]; then ok pnpm "$have"; else bad pnpm "wanted ${want:-an exact pin}, have ${have:-none}: $(last_line "$TMP/pnpm")"; fi
}

# From PyPI: astral.sh is blocked here. Runs outside the repository, where uv does not check its own pin.
setup_uv() {
  want=$(sed -n 's/^required-version = "==\([0-9.]*\)"$/\1/p' pyproject.toml)
  have=$(cd / && uv --version 2>/dev/null | cut -d' ' -f2)
  if [ -n "$want" ] && [ "$have" != "$want" ]; then
    (cd / && timeout 60 uv tool install --force "uv==$want") >"$TMP/uv" 2>&1
    have=$(cd / && uv --version 2>/dev/null | cut -d' ' -f2)
  fi
  if [ -n "$want" ] && [ "$have" = "$want" ]; then ok uv "$have"; else bad uv "wanted ${want:-an exact pin}, have ${have:-none}: $(last_line "$TMP/uv")"; fi
}

setup_gitleaks() {
  want=$(sed -n 's/^ *GITLEAKS_VERSION: //p' .github/workflows/ci.yml)
  sum=$(sed -n 's/^ *GITLEAKS_SHA256: //p' .github/workflows/ci.yml)
  if [ "$(gitleaks version 2>/dev/null)" != "$want" ]; then
    if ! curl -fsSL --max-time 60 -o "$TMP/gitleaks.tar.gz" \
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
  if [ "$(gitleaks version 2>/dev/null)" = "$want" ]; then ok gitleaks "$want"; else bad gitleaks "version $want does not run"; fi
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

start_docker() {
  if ! docker info >/dev/null 2>&1; then
    # setsid, so Docker outlives this script; the subshell keeps it out of the `wait` in pull_images.
    (setsid nohup dockerd >/var/log/dockerd.log 2>&1 </dev/null &)
    waited=0
    while ! docker info >/dev/null 2>&1 && [ "$waited" -lt 30 ]; do
      sleep 1
      waited=$((waited + 1))
    done
  fi
  if docker info >/dev/null 2>&1; then
    ok docker "$(docker version --format '{{.Server.Version}}')"
  else
    bad docker "not running after 30 s: $(last_line /var/log/dockerd.log)"
    return 1
  fi
}

pull_images() {
  n=0
  while read -r name source; do
    [ -n "$name" ] || continue
    n=$((n + 1))
    (
      docker image inspect "$name" >/dev/null 2>&1 ||
        { timeout 200 docker pull -q "$source" && docker tag "$source" "$name"; } >"$TMP/image$n" 2>&1
    ) &
  done <<LIST
$IMAGES
LIST
  wait
  n=0
  while read -r name source; do
    [ -n "$name" ] || continue
    n=$((n + 1))
    if docker image inspect "$name" >/dev/null 2>&1; then
      ok image "$name"
    else
      bad image "$name: $(last_line "$TMP/image$n")"
    fi
  done <<LIST
$IMAGES
LIST
}

setup_node
setup_pnpm
setup_uv
setup_gitleaks
reserve_ports
if start_docker; then pull_images; else echo "  note  the images were not pulled"; fi

if [ "$problems" -eq 0 ]; then echo "CLOUD SETUP: ready"; else echo "CLOUD SETUP: $problems problem(s), see the FAIL lines"; fi
exit 0
