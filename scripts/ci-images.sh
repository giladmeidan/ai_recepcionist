#!/bin/sh
# CI only (T241): keep the Docker images `make up` starts in GitHub's Actions cache, so the legs of a
# pull request load them instead of pulling them from the registry (public.ecr.aws, which answered
# "toomanyrequests: Rate exceeded" in run 49343160574). POSIX sh, run from the repo root.
#
#   key        prints `key=...` and `prefix=...` for $GITHUB_OUTPUT. The key names the Supabase CLI
#              version (it pins every image tag) and a hash of supabase/config.jsonc (it decides which
#              services start) and scripts/storage-images.txt (the S3 servers, T378), so a CLI bump, a
#              service switched on or another digest makes a new entry. A pull request restores the
#              exact key or, failing that, the newest entry of the same CLI.
#   save DIR   `docker save` of the images of this project's running containers (the list comes
#              from Docker after `make up`, not typed by hand) and of every image of
#              scripts/storage-images.txt (pulled if missing), each of those under its local tag
#              (a load need not keep a digest), into DIR/images.tar, with DIR/images.txt.
#              Run only by .github/workflows/ci-images.yml, on main.
#   load DIR   `docker load` of DIR/images.tar. Never fails: a miss or a bad archive prints why and
#              exits 0, and `make up` pulls what is missing, as before T241. The CLI pulls an image
#              only when `docker image inspect` does not find it (supabase/cli v3.4.0,
#              apps/cli/src/command-internal/docker-image-resolve.ts).
# Facts behind it: docs/references/github-actions.md ("Docker image cache").

CONFIG=supabase/config.jsonc
CLI_PACKAGE=node_modules/supabase/package.json

die() {
  echo "ci-images: $*" >&2
  exit 1
}

# The list of the S3 servers' images and how their local tags are named (defines only).
. "$(dirname "$0")/storage.sh"

# Of standard input.
sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum | cut -d' ' -f1
  else
    shasum -a 256 | cut -d' ' -f1
  fi
}

cmd_key() {
  [ -f "$CONFIG" ] || die "no $CONFIG (run from the repo root)"
  [ -f "$STORAGE_IMAGES_FILE" ] || die "no $STORAGE_IMAGES_FILE (run from the repo root)"
  [ -f "$CLI_PACKAGE" ] || die "no $CLI_PACKAGE (run make setup first)"
  version=$(sed -n 's/^[[:space:]]*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CLI_PACKAGE" | head -1)
  case $version in
    '' | *[!0-9A-Za-z.-]*) die "could not read the Supabase CLI version from $CLI_PACKAGE" ;;
  esac
  # Bump v1 when `save` changes what goes into the archive: the writer stops at an existing key,
  # so a changed save never reaches the cache under the old one (T241 review).
  prefix="supabase-images-v1-$(uname -s)-$(uname -m)-cli$version-"
  echo "prefix=$prefix"
  echo "key=$prefix$(cat "$CONFIG" "$STORAGE_IMAGES_FILE" | sha256 | cut -c1-16)"
}

cmd_save() {
  dir=$1
  project=$(sed -n 's/^[[:space:]]*"project_id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$CONFIG" | head -1)
  [ -n "$project" ] || die "could not read project_id from $CONFIG"
  mkdir -p "$dir" || die "cannot make $dir"
  docker ps --filter "label=com.supabase.cli.project=$project" --format '{{.Image}}' | sort -u >"$dir/images.txt" ||
    die "docker ps failed"
  count=$(grep -c . "$dir/images.txt")
  [ "$count" -gt 0 ] || die "no running container of project $project: run make up first"
  names=$(storage_image_names)
  [ -n "$names" ] || die "no image in $STORAGE_IMAGES_FILE"
  TMP=$dir
  for name in $names; do
    if ! ref=$(storage_image_present "$name"); then
      ref=$(storage_image_pull "$name") ||
        die "could not pull the $name image of $STORAGE_IMAGES_FILE: $(tail -n 1 "$dir/storage-pull")"
    fi
    tag=$(storage_image_tag "$(storage_image_refs "$name" | head -n 1)")
    [ "$ref" = "$tag" ] || docker tag "$ref" "$tag" || die "docker tag of the $name image failed"
    echo "$tag" >>"$dir/images.txt"
  done
  rm -f "$dir/storage-pull"
  count=$(grep -c . "$dir/images.txt")
  # One argument per line of the list; the names come from Docker itself.
  # shellcheck disable=SC2046
  docker save -o "$dir/images.tar" $(cat "$dir/images.txt") || die "docker save failed"
  echo "saved $count images ($(du -m "$dir/images.tar" | cut -f1) MB before the cache compresses them):"
  sed 's/^/  /' "$dir/images.txt"
}

cmd_load() {
  dir=$1
  if [ ! -s "$dir/images.tar" ] || [ ! -s "$dir/images.txt" ]; then
    echo "cache miss, pulling: no image archive was restored, so make up pulls the images from the registry"
    exit 0
  fi
  if ! docker load -i "$dir/images.tar" >"$dir/load.log" 2>&1; then
    echo "cache load failed, pulling: docker load said:"
    tail -n 5 "$dir/load.log" | sed 's/^/  /'
    rm -f "$dir/images.tar"
    exit 0
  fi
  rm -f "$dir/images.tar" # 1 GB or more of disk the tests may need
  total=0
  found=0
  while IFS= read -r image; do
    [ -n "$image" ] || continue
    total=$((total + 1))
    if docker image inspect "$image" >/dev/null 2>&1; then
      found=$((found + 1))
      echo "  $image"
    else
      echo "  $image (missing: make up pulls it)"
    fi
  done <"$dir/images.txt"
  if [ "$found" -eq "$total" ]; then
    echo "restored $found images from cache${MATCHED_KEY:+ (entry $MATCHED_KEY)}"
  else
    echo "restored $found of $total images from cache${MATCHED_KEY:+ (entry $MATCHED_KEY)}; make up pulls the rest"
  fi
  exit 0
}

case ${1:-} in
  key) [ $# -eq 1 ] || die "usage: sh scripts/ci-images.sh key"
    cmd_key ;;
  save) [ $# -eq 2 ] || die "usage: sh scripts/ci-images.sh save DIR"
    cmd_save "$2" ;;
  load) [ $# -eq 2 ] || die "usage: sh scripts/ci-images.sh load DIR"
    cmd_load "$2" ;;
  *) die "usage: sh scripts/ci-images.sh key | save DIR | load DIR" ;;
esac
