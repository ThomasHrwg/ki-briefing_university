#!/usr/bin/env bash
# Einzelplatz-Start für macOS und Linux. Doppelklick (macOS: start-mac.command) oder im Terminal ausführen.
set -euo pipefail
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
  echo "Bitte zuerst 'uv' installieren: https://docs.astral.sh/uv/getting-started/installation/"
  echo "Danach dieses Skript erneut starten."
  exit 1
fi

if [ ! -d .venv ]; then
  echo "Richte das Tool ein (einmalig, dauert etwa eine Minute) ..."
  uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python --require-hashes -r requirements.txt
  uv pip install --python .venv/bin/python --no-deps .
fi

if [ ! -f .env ]; then
  cp .env.example .env
  # Lokal ohne HTTPS: sichere Cookies aus, Adresse auf diesen Rechner
  sed -i.bak 's/^KIB_COOKIE_SECURE=true/KIB_COOKIE_SECURE=false/; s#^KIB_BASE_URL=.*#KIB_BASE_URL="http://127.0.0.1:8000"#' .env
  rm -f .env.bak
fi

if [ ! -f data/kibriefing.sqlite3 ]; then
  .venv/bin/kibriefing init
fi

# Beim ersten Start öffnet sich der Einrichtungsassistent (Einmal-Link), danach die Redaktion.
(
  sleep 3
  URL="http://127.0.0.1:8000/admin"
  [ -f data/setup-url.txt ] && URL="$(head -n 1 data/setup-url.txt)"
  (command -v open >/dev/null && open "$URL") || xdg-open "$URL" || true
) &
exec .venv/bin/kibriefing run --host 127.0.0.1 --port 8000
