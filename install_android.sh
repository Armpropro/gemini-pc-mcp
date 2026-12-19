#!/usr/bin/env bash
# ==============================================================================
# Gemini PC & Android Workspace Pro v4.0 - Hardened Termux / Android Installer
# Usage:
#   bash install_android.sh           # Standard Python v4.0 MCP engine
#   bash install_android.sh --rust    # Also compile native Rust Core (v4.0-rust)
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"
BUILD_RUST=0
if [ "${1:-}" = "--rust" ]; then
    BUILD_RUST=1
fi

IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux/files/usr" ]; then
    IS_TERMUX=1
fi

echo "=================================================================="
echo "  Gemini PC & Android Workspace Pro v4.0 - Android / Termux Setup"
echo "=================================================================="

# 1. System packages
if [ "$IS_TERMUX" -eq 1 ] && command -v pkg >/dev/null 2>&1; then
    echo "[1/6] Updating Termux packages..."
    pkg update -y
    pkg install -y python git curl openssl

    if [ ! -d "$HOME/storage/shared" ] && command -v termux-setup-storage >/dev/null 2>&1; then
        echo "[2/6] Requesting Android storage permission (/sdcard)..."
        termux-setup-storage || true
        sleep 3
    else
        echo "[2/6] Shared storage ready."
    fi

    # Install cloudflared (pkg or official ARM64/ARM fallback)
    if ! command -v cloudflared >/dev/null 2>&1; then
        echo "      Installing cloudflared..."
        if ! pkg install -y cloudflared 2>/dev/null; then
            ARCH="$(uname -m)"
            CF_ARCH=""
            case "$ARCH" in
                aarch64|arm64) CF_ARCH="arm64" ;;
                armv7l|armv8l|arm) CF_ARCH="arm" ;;
                x86_64) CF_ARCH="amd64" ;;
            esac
            if [ -n "$CF_ARCH" ]; then
                CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$CF_ARCH"
                curl -fSL "$CF_URL" -o "$PREFIX/bin/cloudflared" && chmod +x "$PREFIX/bin/cloudflared" || \
                    echo "      [WARN] cloudflared download skipped (local LAN/OpenHands mode still works)"
            fi
        fi
    fi

    if [ "$BUILD_RUST" -eq 1 ]; then
        echo "      Installing Rust toolchain for native v4.0-rust core..."
        pkg install -y rust binutils pkg-config
    fi
else
    echo "[1/6] Linux/Android container environment detected."
    echo "[2/6] Checking runtime..."
fi

# 2. Python dependencies
echo "[3/6] Installing Python dependencies..."
PYTHON_BIN="$(command -v python3 || command -v python || true)"
if [ -z "$PYTHON_BIN" ]; then
    echo "[ERROR] Python 3 not found. Run: pkg install python"
    exit 1
fi
"$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
"$PYTHON_BIN" -m pip install -r "$APP_DIR/requirements.txt"

# 3. Optional native Rust Core build
if [ "$BUILD_RUST" -eq 1 ]; then
    if command -v cargo >/dev/null 2>&1 && [ -d "$APP_DIR/rust-core" ]; then
        echo "[4/6] Compiling Rust Core (release mode, optimized for Android)..."
        (cd "$APP_DIR/rust-core" && cargo build --release)
        cp -f "$APP_DIR/rust-core/target/release/gemini-pc-mcp-core" "$APP_DIR/gemini-pc-mcp-core"
        chmod +x "$APP_DIR/gemini-pc-mcp-core"
        echo "      [OK] Built native binary: gemini-pc-mcp-core"
    else
        echo "[4/6] [WARN] cargo not found, using Python v4.0 engine."
    fi
else
    echo "[4/6] Skipping Rust build (use --rust to compile native core)."
fi

# 4. Per-device secret & Android workspace
echo "[5/6] Configuring per-device secret and workspace..."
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
[ -f "$APP_DIR/.access_scope" ] || echo "full" > "$APP_DIR/.access_scope"
chmod +x "$APP_DIR/start_android.sh" "$APP_DIR/install_android.sh" 2>/dev/null || true

# Termux:Boot auto-start script
if [ "$IS_TERMUX" -eq 1 ]; then
    mkdir -p "$HOME/.termux/boot"
    cat > "$HOME/.termux/boot/gemini-pc-mcp.sh" <<EOF
#!/usr/bin/env bash
termux-wake-lock 2>/dev/null || true
cd "$APP_DIR"
bash "$APP_DIR/start_android.sh" --restart
EOF
    chmod +x "$HOME/.termux/boot/gemini-pc-mcp.sh"
fi

# 5. Start and verify healthcheck
echo "[6/6] Starting server and running health check..."
bash "$APP_DIR/start_android.sh" --restart

PORT="$(tr -d '[:space:]' < "$APP_DIR/.mcp_port" 2>/dev/null || echo 8000)"
WS_PATH="$(tr -d '\r\n' < "$APP_DIR/.workspace_path")"
HEALTH_OK=0
for _ in $(seq 1 15); do
    if curl -fsS "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1; then
        HEALTH_OK=1
        break
    fi
    sleep 1
done

if [ "$HEALTH_OK" -eq 1 ]; then
    echo ""
    echo "=================================================================="
    echo "  Setup Verified OK (v4.0.0)"
    echo "=================================================================="
    echo "  Workspace   : $WS_PATH"
    echo "  Dashboard   : http://127.0.0.1:$PORT"
    echo "  Local MCP   : http://127.0.0.1:$PORT/$SECRET/mcp"
    echo "  OpenAPI 3.1 : http://127.0.0.1:$PORT/$SECRET/openapi.json"
    if [ -f "$APP_DIR/current_tunnel_url.txt" ] && [ -s "$APP_DIR/current_tunnel_url.txt" ]; then
        echo "  Public MCP  : $(tr -d '\r\n' < "$APP_DIR/current_tunnel_url.txt")"
    fi
    echo ""
    echo "  OpenHands / MCP config:"
    echo "  {\"mcpServers\":{\"android-workspace\":{\"url\":\"http://127.0.0.1:$PORT/$SECRET/mcp\"}}}"
    echo "=================================================================="
else
    echo ""
    echo "[ERROR] Server did not pass /healthz within 15s. Recent stderr:"
    tail -n 20 "$APP_DIR/server_stderr.log" 2>/dev/null || true
    exit 1
fi
