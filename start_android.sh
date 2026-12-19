#!/usr/bin/env bash
# ==============================================================================
# Gemini PC & Android Workspace Pro v4.0 - Android / Termux / Linux Launcher
# Auto-prefers native Rust Core binary if built, otherwise Python v4.0 engine.
# Usage: bash start_android.sh [--background | --restart | --stop]
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

ACTION="${1:---background}"
PYTHON_BIN="$(command -v python3 || command -v python || true)"
PORT="8000"
if [ -f "$APP_DIR/.mcp_port" ]; then
    PORT="$(tr -d '[:space:]' < "$APP_DIR/.mcp_port")"
fi

stop_all() {
    for pf in "$APP_DIR/.server.pid" "$APP_DIR/.tunnel.pid"; do
        if [ -f "$pf" ]; then
            kill "$(cat "$pf")" 2>/dev/null || true
            rm -f "$pf"
        fi
    done
    pkill -f "$APP_DIR/server.py" 2>/dev/null || true
    pkill -f "$APP_DIR/gemini-pc-mcp-core" 2>/dev/null || true
    pkill -f "cloudflared tunnel" 2>/dev/null || true
    echo "[OK] Stopped Android MCP Server and Tunnel."
}

start_all() {
    if [ ! -f "$APP_DIR/.mcp_secret" ] || [ ! -s "$APP_DIR/.mcp_secret" ]; then
        "$PYTHON_BIN" -c "import secrets; open('$APP_DIR/.mcp_secret','w',encoding='ascii').write(secrets.token_urlsafe(24))"
    fi
    SECRET="$(tr -d '[:space:]' < "$APP_DIR/.mcp_secret")"

    if command -v termux-wake-lock >/dev/null 2>&1; then
        termux-wake-lock 2>/dev/null || true
    fi

    if [ -x "$APP_DIR/gemini-pc-mcp-core" ]; then
        nohup "$APP_DIR/gemini-pc-mcp-core" > "$APP_DIR/server_stdout.log" 2> "$APP_DIR/server_stderr.log" &
        ENGINE="rust"
    else
        nohup "$PYTHON_BIN" "$APP_DIR/server.py" > "$APP_DIR/server_stdout.log" 2> "$APP_DIR/server_stderr.log" &
        ENGINE="python"
    fi
    echo $! > "$APP_DIR/.server.pid"
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] Started v4.0 ($ENGINE, PID $!) on port $PORT" >> "$APP_DIR/service.log"

    sleep 2
    rm -f "$APP_DIR/tunnel.log"
    if command -v cloudflared >/dev/null 2>&1; then
        if [ -f "$APP_DIR/.tunnel_token" ] && [ -s "$APP_DIR/.tunnel_token" ]; then
            TOKEN="$(tr -d '[:space:]' < "$APP_DIR/.tunnel_token")"
            nohup cloudflared tunnel run --token "$TOKEN" > "$APP_DIR/tunnel.log" 2>&1 &
            echo $! > "$APP_DIR/.tunnel.pid"
            if [ -f "$APP_DIR/.tunnel_hostname" ]; then
                HOST="$(tr -d '[:space:]' < "$APP_DIR/.tunnel_hostname")"
                echo "https://$HOST/$SECRET/mcp" > "$APP_DIR/current_tunnel_url.txt"
            fi
        else
            nohup cloudflared tunnel --url "http://127.0.0.1:$PORT" --logfile "$APP_DIR/tunnel.log" >/dev/null 2>&1 &
            echo $! > "$APP_DIR/.tunnel.pid"
            for _ in $(seq 1 12); do
                URL="$(grep -Eo 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$APP_DIR/tunnel.log" 2>/dev/null | head -n 1 || true)"
                if [ -n "$URL" ]; then
                    echo "$URL/$SECRET/mcp" > "$APP_DIR/current_tunnel_url.txt"
                    break
                fi
                sleep 1
            done
        fi
    else
        echo "http://127.0.0.1:$PORT/$SECRET/mcp" > "$APP_DIR/current_tunnel_url.txt"
    fi

    echo "[OK] Android MCP Server v4.0 ($ENGINE) running at http://127.0.0.1:$PORT/$SECRET/mcp"
}

case "$ACTION" in
    --stop|stop)
        stop_all
        ;;
    --restart|restart)
        stop_all
        sleep 1
        start_all
        ;;
    --background|start|*)
        start_all
        ;;
esac
