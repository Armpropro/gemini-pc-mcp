#!/usr/bin/env bash
# ==============================================================================
# Gemini PC Workspace Pro v3.2 - 1-Command Android / Termux Installer
# Supports full file & project management for OpenHands, Gemini, ChatGPT,
# Claude, OpenCode, and any MCP-compatible AI agent on Android.
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux/files/usr" ]; then
    IS_TERMUX=1
fi

echo "=================================================================="
echo "  Gemini PC Workspace Pro v3.2 - Android / Termux Setup"
echo "=================================================================="

# 1. Install system dependencies
if [ "$IS_TERMUX" -eq 1 ] && command -v pkg >/dev/null 2>&1; then
    echo "[1/5] Updating Termux packages..."
    pkg update -y >/dev/null 2>&1 || true
    pkg install -y python git curl openssl >/dev/null 2>&1 || true

    # Request Android shared storage access so AI can manage /sdcard files
    if [ ! -d "$HOME/storage/shared" ] && command -v termux-setup-storage >/dev/null 2>&1; then
        echo "[2/5] Requesting Android storage permission..."
        termux-setup-storage || true
        sleep 2
    else
        echo "[2/5] Storage directory ready."
    fi

    # Optional: install cloudflared for public HTTPS tunnel
    if ! command -v cloudflared >/dev/null 2>&1; then
        echo "      Installing cloudflared (optional, for remote AI connectors)..."
        pkg install -y cloudflared >/dev/null 2>&1 || echo "      (Skipped cloudflared - local LAN/OpenHands mode still works)"
    fi
else
    echo "[1/5] Non-Termux Linux/Android environment detected."
    echo "[2/5] Checking Python environment..."
fi

# 2. Install Python requirements
echo "[3/5] Installing Python dependencies..."
PYTHON_BIN="$(command -v python3 || command -v python)"
if [ -z "$PYTHON_BIN" ]; then
    echo "[ERROR] Python 3 is required but was not found."
    exit 1
fi
"$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
"$PYTHON_BIN" -m pip install -r "$APP_DIR/requirements.txt"

# 3. Create per-device secret & default Android workspace
echo "[4/5] Configuring secret token and Android workspace..."
if [ ! -f "$APP_DIR/.mcp_secret" ] || [ ! -s "$APP_DIR/.mcp_secret" ]; then
    "$PYTHON_BIN" -c "import secrets; open('$APP_DIR/.mcp_secret','w',encoding='ascii').write(secrets.token_urlsafe(24))"
fi
SECRET="$(tr -d '[:space:]' < "$APP_DIR/.mcp_secret")"

if [ ! -f "$APP_DIR/.workspace_path" ]; then
    if [ -d "$HOME/storage/shared" ]; then
        echo "$HOME/storage/shared" > "$APP_DIR/.workspace_path"
    elif [ -d "/sdcard" ]; then
        echo "/sdcard" > "$APP_DIR/.workspace_path"
    else
        echo "$HOME" > "$APP_DIR/.workspace_path"
    fi
fi

if [ ! -f "$APP_DIR/.access_scope" ]; then
    echo "full" > "$APP_DIR/.access_scope"
fi

chmod +x "$APP_DIR/start_android.sh" "$APP_DIR/install_android.sh" 2>/dev/null || true

# Optional Termux:Boot auto-start hook
if [ "$IS_TERMUX" -eq 1 ]; then
    mkdir -p "$HOME/.termux/boot"
    cat > "$HOME/.termux/boot/gemini-pc-mcp.sh" <<EOF
#!/usr/bin/env bash
termux-wake-lock 2>/dev/null || true
cd "$APP_DIR"
bash "$APP_DIR/start_android.sh" --background
EOF
    chmod +x "$HOME/.termux/boot/gemini-pc-mcp.sh"
fi

# 4. Launch service
echo "[5/5] Starting MCP Server..."
bash "$APP_DIR/start_android.sh" --restart

PORT="8000"
if [ -f "$APP_DIR/.mcp_port" ]; then
    PORT="$(tr -d '[:space:]' < "$APP_DIR/.mcp_port")"
fi
WS_PATH="$(tr -d '\r\n' < "$APP_DIR/.workspace_path")"

echo ""
echo "=================================================================="
echo "  Setup Complete (v3.2.0)"
echo "=================================================================="
echo "  Workspace   : $WS_PATH"
echo "  Dashboard   : http://127.0.0.1:$PORT"
echo "  Local MCP   : http://127.0.0.1:$PORT/$SECRET/mcp"
echo "  OpenAPI 3.1 : http://127.0.0.1:$PORT/$SECRET/openapi.json"
echo ""
if [ -f "$APP_DIR/current_tunnel_url.txt" ] && [ -s "$APP_DIR/current_tunnel_url.txt" ]; then
    echo "  Public MCP  : $(tr -d '\r\n' < "$APP_DIR/current_tunnel_url.txt")"
fi
echo ""
echo "  OpenHands / MCP Client config snippet:"
echo "  {\"mcpServers\":{\"android-workspace\":{\"url\":\"http://127.0.0.1:$PORT/$SECRET/mcp\"}}}"
echo ""
echo "  Commands:"
echo "    Start     : bash start_android.sh --background"
echo "    Restart   : bash start_android.sh --restart"
echo "    Stop      : bash start_android.sh --stop"
echo "=================================================================="
