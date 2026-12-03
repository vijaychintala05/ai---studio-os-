# Download the published image for one release and prove it belongs to the files in this folder. Not run directly:
# ops/upgrade.sh sources it when ops/update.sh starts it with STUDIOOS_UPDATE_SOURCE=registry.
# Needs fail() from ops/_common.sh and STUDIOOS_REGISTRY_IMAGE (for example ghcr.io/<owner>/studioos-app).

REGISTRY_IMAGE_PATTERN='^[a-z0-9]+([._-][a-z0-9]+)*(:[0-9]+)?(/[a-z0-9]+([._-][a-z0-9]+)*)+$'

# registry_prepare_image VERSION
# Downloads $STUDIOOS_REGISTRY_IMAGE:VERSION, checks it was built from THIS checkout (commit and version labels), and tags it
# studioos-app:VERSION on this machine, which is the name compose.yaml already uses. Changes nothing else.
registry_prepare_image() {
  local version="$1" image="${STUDIOOS_REGISTRY_IMAGE:-}" ref want got digest
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "The version '$version' is not valid. Nothing was changed."
  [[ -n "$image" && "$image" =~ $REGISTRY_IMAGE_PATTERN ]] \
    || fail "STUDIOOS_REGISTRY_IMAGE is not set or not valid (for example ghcr.io/owner/studioos-app). Nothing was changed."
  ref="$image:$version"
  say "Downloading $ref"
  docker pull "$ref" >&2 || fail "Could not download $ref. If it asks you to sign in, run once: docker login ghcr.io (with a read-only token; see RUNBOOK.md). Nothing was changed."
  want=$(git rev-parse HEAD 2>/dev/null) || fail "This folder is not a Git checkout. Nothing was changed."
  got=$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$ref") || fail "Could not read the downloaded image. Nothing was changed."
  [[ "$got" == "$want" ]] || fail "The downloaded image was not built from the files in this folder (image: ${got:-unknown}, folder: $want). Nothing was changed."
  got=$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.version" }}' "$ref") || fail "Could not read the downloaded image. Nothing was changed."
  [[ "$got" == "$version" ]] || fail "The downloaded image is for version ${got:-unknown}, not $version. Nothing was changed."
  digest=$(docker image inspect --format '{{ index .RepoDigests 0 }}' "$ref") || fail "Could not read the image fingerprint. Nothing was changed."
  [[ "$digest" =~ @sha256:[a-f0-9]{64}$ ]] || fail "The image fingerprint is not valid. Nothing was changed."
  docker tag "$ref" "studioos-app:$version" || fail "Could not name the downloaded image. Nothing was changed."
  printf '%s\n' "$digest" > ".registry-digest-$version"
  echo "Image fingerprint: ${digest#*@}"
}
