#!/bin/bash
# Build once for a dedicated loopback presentation. Compatible with Bash 3.2.
set -eu

case "${1:-}" in
    '') browser=1 ;;
    --no-browser) browser=0 ;;
    *) printf 'Usage: scripts/start-pres.sh [--no-browser]\n' >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { printf 'Usage: scripts/start-pres.sh [--no-browser]\n' >&2; exit 2; }

root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
port="${PRESENTATION_PORT:-5174}"
if ! [[ "$port" =~ ^[1-9][0-9]{3,4}$ ]] || [ "$port" -gt 65535 ]; then
    printf 'PRESENTATION_PORT must be between 1000 and 65535.\n' >&2
    exit 2
fi
if [ ! -x "$root/.venv/bin/python" ] || [ ! -x node_modules/.bin/vite ]; then
    printf 'Install the existing backend and frontend dependencies first. See README.md.\n' >&2
    exit 1
fi

server_args=(-m uvicorn app.presentation_launcher:create_presentation_app
    --factory --app-dir backend --host 127.0.0.1 --port "$port")

port_occupied() {
    printf 'Presentation port %s is occupied. Set PRESENTATION_PORT to use another port.\n' "$port" >&2
    exit 1
}

listener="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t || :)"
if [ -n "$listener" ]; then
    # Match both the presentation server invocation and this checkout.
    [[ "$listener" =~ ^[1-9][0-9]*$ ]] || port_occupied
    command_line="$(ps -ww -p "$listener" -o command=)" || port_occupied
    [[ "$command_line" == *" ${server_args[*]}" ]] || port_occupied
    lsof -a -p "$listener" -d cwd -Fn | grep -Fxq -- "n$root" || port_occupied

    printf '[presentation] Stopping the current presentation server on port %s.\n' "$port"
    kill -TERM "$listener" || port_occupied
    shutdown_deadline=$((SECONDS + 30))
    while kill -0 "$listener" 2>/dev/null; do
        if [ "$SECONDS" -ge "$shutdown_deadline" ]; then
            printf 'The presentation server on port %s did not stop within 30 seconds.\n' "$port" >&2
            exit 1
        fi
        sleep 1
    done
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
        port_occupied
    fi
fi

export DEMO_IDENTITY_ENABLED=true
export ORCHESTRATION_BETA="${ORCHESTRATION_BETA:-true}"
export ASSISTANT_MODE="${ASSISTANT_MODE:-openai}"
export PRESENTATION_MANIFEST="${PRESENTATION_MANIFEST:-$root/scripts/presentation.json}"
PRESENTATION_DIST="$(mktemp -d "${TMPDIR:-/tmp}/gallup-presentation.XXXXXXXX")"
export PRESENTATION_DIST
server_pid=''

cleanup() {
    if [ -n "$server_pid" ]; then
        kill -TERM "$server_pid" 2>/dev/null || :
        wait "$server_pid" 2>/dev/null || :
    fi
    rm -rf -- "$PRESENTATION_DIST"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

printf '[presentation] Building frontend\n'
npm run typecheck
VITE_PRESENTATION_MODE=true VITE_API_BASE_URL=/api \
    ./node_modules/.bin/vite build --config frontend/vite.config.ts --outDir "$PRESENTATION_DIST" --emptyOutDir

url="http://127.0.0.1:$port"
env -u PYTHONPATH "$root/.venv/bin/python" "${server_args[@]}" &
server_pid=$!
deadline=$((SECONDS + 45))
until curl --noproxy '*' --silent --fail --max-time 1 "$url/api/health" >/dev/null; do
    kill -0 "$server_pid" 2>/dev/null || { wait "$server_pid"; exit 1; }
    if [ "$SECONDS" -ge "$deadline" ]; then
        printf '[presentation] Startup timed out at %s.\n' "$url" >&2
        exit 1
    fi
    sleep 1
done

printf '[presentation] Readiness screen at %s. Ctrl+C stops the server.\n' "$url"
if [ "$browser" -eq 1 ] && command -v open >/dev/null 2>&1; then
    open "$url" || :
fi
wait "$server_pid"
