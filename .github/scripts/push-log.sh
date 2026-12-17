#!/usr/bin/env bash
# Publica o log de um job no ramo "ci-logs" (para diagnóstico remoto dos builds).
# Uso: push-log.sh <nome> <status> <arquivo-de-log>
set -u
NAME="$1"; STATUS="$2"; LOG="${3:-}"
TMP="$(mktemp -d)"
git config --global user.name "danhub-ci"
git config --global user.email "ci@danhub.local"
REMOTE="https://x-access-token:${GH_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
if git clone --quiet --depth 1 --branch ci-logs "$REMOTE" "$TMP/logs" 2>/dev/null; then :; else
  mkdir -p "$TMP/logs" && cd "$TMP/logs" && git init -q && git checkout -q -b ci-logs && git remote add origin "$REMOTE" && cd - >/dev/null
fi
mkdir -p "$TMP/logs/run-${GITHUB_RUN_NUMBER}"
{
  echo "job=$NAME status=$STATUS run=${GITHUB_RUN_NUMBER} sha=${GITHUB_SHA}"
  echo "----"
  if [ -n "$LOG" ] && [ -f "$LOG" ]; then tail -c 200000 "$LOG"; fi
} > "$TMP/logs/run-${GITHUB_RUN_NUMBER}/${NAME}.log"
echo "$NAME $STATUS" >> "$TMP/logs/run-${GITHUB_RUN_NUMBER}/STATUS"
cd "$TMP/logs"
git add -A && git commit -qm "logs run ${GITHUB_RUN_NUMBER} ${NAME} ${STATUS}" || true
for i in 1 2 3; do git push -q origin ci-logs && break; git pull -q --rebase origin ci-logs || true; sleep 3; done
