#!/usr/bin/env bash
# Run the local hosted app and background worker. Ctrl+C stops both.
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

if ! command -v npm >/dev/null || ! node --permission -e '' >/dev/null 2>&1; then
  echo 'Install Node.js 24 with npm to run Studio and its FEEL calculations.' >&2
  exit 1
fi

if [[ ! -f .env.hosted ]]; then
  cp .env.hosted.dev.example .env.hosted
  echo 'Created .env.hosted. Add your model API key there to enable chat.'
fi

if [[ ! -x .venv/bin/python ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv --python python3
  else
    python3 -m venv .venv
  fi
fi

# Reinstall only when requirements change or a previous install failed.
requirements_hash=$(cat requirements.txt requirements-hosted.txt | sha256sum | cut -d ' ' -f 1)
if [[ ! -f .venv/.hosted-requirements ]] || [[ $(cat .venv/.hosted-requirements) != "$requirements_hash" ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python .venv/bin/python -r requirements-hosted.txt
  else
    .venv/bin/python -m ensurepip --upgrade
    .venv/bin/python -m pip install -r requirements-hosted.txt
  fi
  printf '%s\n' "$requirements_hash" > .venv/.hosted-requirements
fi

.venv/bin/python - <<'PY'
import socket
with socket.socket() as listener:
    # Match Uvicorn so recently closed connections do not prevent a restart.
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listener.bind(('127.0.0.1', 8000))
    except OSError:
        raise SystemExit('Port 8000 is unavailable. Stop the existing server and try again.')
PY
feel_dir=asklit/hosted/feel_runtime
feel_stamp="$feel_dir/node_modules/.asklit-requirements"
feel_hash=$(cat "$feel_dir/package.json" "$feel_dir/package-lock.json" | sha256sum | cut -d ' ' -f 1)
if [[ ! -f "$feel_stamp" || $(cat "$feel_stamp") != "$feel_hash" ]] ||
   ! (cd "$feel_dir" && node --input-type=module -e 'import "@bpmn-io/feelin"' 2>/dev/null); then
  npm ci --prefix "$feel_dir" --omit=dev --ignore-scripts --no-audit --no-fund
  printf '%s\n' "$feel_hash" > "$feel_stamp"
fi

.venv/bin/python -m asklit.hosted init-db

children=()
cleanup() {
  trap - EXIT INT TERM
  if ((${#children[@]})); then
    kill "${children[@]}" 2>/dev/null || true
    wait "${children[@]}" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

.venv/bin/python -m uvicorn asklit.hosted.app:create_app --factory \
  --reload --host 127.0.0.1 --port 8000 --no-access-log &
children+=("$!")
.venv/bin/python -m asklit.hosted.worker &
children+=("$!")

echo 'Starting AskLit at http://localhost:8000 — Ctrl+C stops the server and worker.'
.venv/bin/python - <<'PY'
import json
import time
from urllib.error import URLError
from urllib.request import urlopen

for attempt in range(60):
    try:
        with urlopen('http://127.0.0.1:8000/health', timeout=1) as response:
            if json.load(response).get('status') == 'ok':
                print('AskLit is ready: http://localhost:8000', flush=True)
                break
    except (OSError, URLError, ValueError):
        pass
    time.sleep(0.5)
else:
    raise SystemExit('The API did not become healthy. Check the startup errors above.')
PY
# If either process exits, clean up its companion as well.
wait -n "${children[@]}"
