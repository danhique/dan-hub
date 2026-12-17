#!/usr/bin/env bash
# Dan Hub — instala dependências e inicia o servidor (Linux, macOS, Raspberry Pi).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/server"

if [ ! -d .venv ]; then
  echo "Criando ambiente virtual..."
  python3 -m venv .venv
fi
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

if [ ! -f danhub/static/index.html ]; then
  echo "Compilando a interface (requer Node.js 18+)..."
  (cd "$ROOT/web" && npm install && npm run build)
fi

exec .venv/bin/python -m danhub "$@"
