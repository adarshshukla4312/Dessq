#!/usr/bin/env sh
# Remote deployment script executed inside the Freestyle VM by GitHub Actions.
# Expects env vars:
#   GHCR_OWNER, IMAGE_TAG, DEPLOY_REF (optional, default origin/main)
#   GHCR_USER, GHCR_TOKEN (optional for private GHCR packages; never persisted)
#
# Syncs compose/init files from git without touching .env, pulls immutable GHCR
# image tags, aligns bind-mount and hf_cache ownership to the image UID/GID,
# brings up the stack, rolls back automatically if startup fails, and prunes
# stale images older than 24h to keep the 32 GB VM disk healthy.
set -eu
set +x

APP_DIR="${APP_DIR:-/opt/dessq}"
STATE_FILE="$APP_DIR/.deploy_state"
COMPOSE_FILE="docker-compose.prod.yml"
DEPLOY_REF="${DEPLOY_REF:-origin/main}"
export GHCR_OWNER="${GHCR_OWNER:?GHCR_OWNER is required}"
export IMAGE_TAG="${IMAGE_TAG:?IMAGE_TAG is required}"

cleanup() {
  docker logout ghcr.io >/dev/null 2>&1 || true
}
trap cleanup EXIT

cd "$APP_DIR"

PREV_TAG=""
if [ -f "$STATE_FILE" ]; then
  PREV_TAG="$(awk -F= '/^DEPLOYED_TAG=/{print $2}' "$STATE_FILE" | tail -n 1 || true)"
fi

echo "=== Dessq Deploy: tag=$IMAGE_TAG prev=${PREV_TAG:-none} ==="

# Sync repo files (leaves gitignored .env, logs/, data/voice_recordings/ untouched)
if [ "${SKIP_GIT_SYNC:-false}" != "true" ]; then
  git fetch --depth 1 origin main
  if [ "$DEPLOY_REF" = "origin/main" ]; then
    git reset --hard origin/main
  else
    git fetch --depth 1 origin "$DEPLOY_REF" 2>/dev/null || true
    git reset --hard "$DEPLOY_REF" 2>/dev/null || git reset --hard origin/main
  fi
else
  echo "Skipping git sync (rollback mode)"
fi

# Ephemeral GHCR login (supports private or public packages without storing creds)
if [ -n "${GHCR_TOKEN:-}" ] && [ -n "${GHCR_USER:-}" ]; then
  printf '%s' "$GHCR_TOKEN" | docker login ghcr.io -u "$GHCR_USER" --password-stdin >/dev/null
  echo "Authenticated ephemerally to ghcr.io"
fi

align_ownership() {
  backend_img="ghcr.io/${GHCR_OWNER}/dessq-backend:${IMAGE_TAG}"
  uid="$(docker run --rm --entrypoint id "$backend_img" -u)"
  gid="$(docker run --rm --entrypoint id "$backend_img" -g)"
  echo "Aligning writable paths to ${uid}:${gid}"
  mkdir -p "$APP_DIR/logs" "$APP_DIR/data/voice_recordings"
  chown -R "${uid}:${gid}" "$APP_DIR/logs" "$APP_DIR/data/voice_recordings"
  if docker volume inspect dessq_hf_cache >/dev/null 2>&1; then
    docker run --rm \
      -v dessq_hf_cache:/cache \
      --entrypoint sh \
      alpine:3.20 \
      -c "chown -R ${uid}:${gid} /cache" >/dev/null 2>&1 || true
  fi
}

bring_up() {
  target_tag="$1"
  IMAGE_TAG="$target_tag" docker compose -f "$COMPOSE_FILE" pull mcp-postgres backend frontend
  align_ownership
  IMAGE_TAG="$target_tag" docker compose -f "$COMPOSE_FILE" up -d --wait --wait-timeout 240 --remove-orphans
}

if ! bring_up "$IMAGE_TAG"; then
  echo "ERROR: Deploy failed for tag=$IMAGE_TAG" >&2
  if [ -n "$PREV_TAG" ] && [ "$PREV_TAG" != "$IMAGE_TAG" ]; then
    echo "=== Rolling back to previous tag=$PREV_TAG ===" >&2
    IMAGE_TAG="$PREV_TAG" docker compose -f "$COMPOSE_FILE" up -d --wait --wait-timeout 180 --remove-orphans || true
  fi
  exit 1
fi

{
  echo "DEPLOYED_TAG=$IMAGE_TAG"
  echo "PREVIOUS_TAG=${PREV_TAG:-}"
  echo "DEPLOYED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$STATE_FILE"

docker image prune -f --filter "until=24h" >/dev/null 2>&1 || true

echo "=== Services ==="
IMAGE_TAG="$IMAGE_TAG" docker compose -f "$COMPOSE_FILE" ps
echo "=== Disk ==="
df -h /
echo "DEPLOY_OK tag=$IMAGE_TAG prev=${PREV_TAG:-none}"
