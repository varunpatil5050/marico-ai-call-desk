#!/bin/bash
set -euo pipefail

cd -- "$(dirname -- "$0")"

for candidate in "./.venv/bin/python" "/opt/anaconda3/bin/python3" "$(command -v python3 || true)"; do
    if [[ -n "$candidate" && -x "$candidate" ]] &&
        "$candidate" -c 'import fastapi, httpx, openpyxl, uvicorn, dotenv; from websockets.asyncio.client import connect' >/dev/null 2>&1; then
        exec "$candidate" -m marico.launch "$@"
    fi
done

if ! command -v python3 >/dev/null; then
    echo "Python 3.12 or 3.13 is required to start Marico."
    exit 1
fi

if [[ ! -x "./.venv/bin/python" ]]; then
    python3 -m venv .venv
fi
echo "Installing the prototype's dependencies in its local environment."
./.venv/bin/python -m pip install -r requirements.txt
exec ./.venv/bin/python -m marico.launch "$@"
