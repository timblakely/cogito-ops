#!/usr/bin/env bash
set -euo pipefail

APP_NAME="${1:?usage: build.sh <operator|moonlight-proxy> [tag]}"
FENRIR_REV="37a1dbd9caa8a9bb15c418726e90686100b5e277"
TAG="${2:-${FENRIR_REV:0:12}-$(date -u +%Y%m%d%H%M%S)}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

case "${APP_NAME}" in
  operator) IMAGE_NAME="fenrir-operator" ;;
  moonlight-proxy) IMAGE_NAME="fenrir-moonlight-proxy" ;;
  *) echo "unsupported APP_NAME: ${APP_NAME}" >&2; exit 1 ;;
esac

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

git init -q "${TMP_DIR}/fenrir"
git -C "${TMP_DIR}/fenrir" fetch --depth 1 https://github.com/shrinedogg/fenrir.git "${FENRIR_REV}"
git -C "${TMP_DIR}/fenrir" checkout -q --detach FETCH_HEAD

if [ "${APP_NAME}" = "operator" ]; then
  git -C "${TMP_DIR}/fenrir" apply --check "${SCRIPT_DIR}/app-registration-37a1dbd9.patch"
  git -C "${TMP_DIR}/fenrir" apply "${SCRIPT_DIR}/app-registration-37a1dbd9.patch"
fi

exec "${REPO_ROOT}/scripts/build-zot-image.sh" \
  "${IMAGE_NAME}" \
  "${TAG}" \
  "${TMP_DIR}/fenrir" \
  --opt "build-arg:APP_NAME=${APP_NAME}" \
  --opt "label:org.opencontainers.image.source=https://github.com/shrinedogg/fenrir" \
  --opt "label:org.opencontainers.image.revision=${FENRIR_REV}"
