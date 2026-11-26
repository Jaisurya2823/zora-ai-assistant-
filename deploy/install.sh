#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════════
# Zora AI Assistant — Installer
# ═══════════════════════════════════════════════════════════════════════════════
# Usage:
#   chmod +x deploy/install.sh
#   ./deploy/install.sh
#
# What it does:
#   1. Creates /opt/zora and copies the project there
#   2. Creates a Python virtualenv and installs dependencies
#   3. Copies .env.example → /opt/zora/.env (edit it before starting)
#   4. Installs the systemd service (zora.service)
#   5. Enables and starts the service
#
# Requirements:
#   - Ubuntu / Debian / Fedora / Arch (or any systemd Linux)
#   - Python 3.10+
#   - sudo access
# ═══════════════════════════════════════════════════════════════════════════════

set -euo pipefail

INSTALL_DIR="/opt/zora"
SERVICE_FILE="/etc/systemd/system/zora.service"
CURRENT_USER="$(whoami)"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

RED='\033[0;31m'
GRN='\033[0;32m'
YLW='\033[1;33m'
NC='\033[0m'

info()  { echo -e "${GRN}[OK]${NC}  $*"; }
warn()  { echo -e "${YLW}[!!]${NC}  $*"; }
error() { echo -e "${RED}[ERR]${NC} $*" >&2; exit 1; }

# ── 0. Checks ─────────────────────────────────────────────────────────────────

echo ""
echo "  ╔═══════════════════════════════════╗"
echo "  ║   Zora AI Assistant — Installer   ║"
echo "  ╚═══════════════════════════════════╝"
echo ""

command -v python3 >/dev/null 2>&1 || error "python3 not found. Install Python 3.10+."
PYTHON_VERSION=$(python3 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
info "Python $PYTHON_VERSION detected."

if ! python3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"; then
    error "Python 3.10+ required (found $PYTHON_VERSION)."
fi

command -v systemctl >/dev/null 2>&1 || warn "systemctl not found — skipping service setup."
HAS_SYSTEMD=$(command -v systemctl >/dev/null 2>&1 && echo "yes" || echo "no")

# ── 1. Install directory ───────────────────────────────────────────────────────

info "Creating install directory at $INSTALL_DIR ..."
sudo mkdir -p "$INSTALL_DIR"
sudo chown "$CURRENT_USER:$CURRENT_USER" "$INSTALL_DIR"

info "Copying project files ..."
rsync -a --exclude="__pycache__" --exclude="*.pyc" --exclude=".git" \
      --exclude="venv" --exclude=".env" --exclude="*.db" --exclude="logs/" \
      "$PROJECT_DIR/" "$INSTALL_DIR/"

# ── 2. Virtualenv + dependencies ──────────────────────────────────────────────

info "Creating virtual environment ..."
python3 -m venv "$INSTALL_DIR/venv"

info "Installing Python dependencies ..."
"$INSTALL_DIR/venv/bin/pip" install --quiet --upgrade pip
"$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.txt"

# ── 3. .env file ──────────────────────────────────────────────────────────────

if [ ! -f "$INSTALL_DIR/.env" ]; then
    cp "$INSTALL_DIR/.env.example" "$INSTALL_DIR/.env"
    warn ".env created from template — EDIT it before starting:"
    warn "  nano $INSTALL_DIR/.env"
    warn "  (Set GROQ_API_KEY at minimum.)"
else
    info ".env already exists — keeping existing configuration."
fi

# ── 4. Workspace directory ────────────────────────────────────────────────────

WORKSPACE="$HOME/.zora/workspace"
mkdir -p "$WORKSPACE"
info "Workspace: $WORKSPACE"

# ── 5. Systemd service ────────────────────────────────────────────────────────

if [ "$HAS_SYSTEMD" = "yes" ]; then
    info "Installing systemd service ..."
    # Patch the service file with the actual user and install dir
    sed -e "s|CHANGE_TO_YOUR_USER|$CURRENT_USER|g" \
        -e "s|/opt/zora|$INSTALL_DIR|g" \
        "$INSTALL_DIR/deploy/zora.service" | sudo tee "$SERVICE_FILE" > /dev/null

    sudo systemctl daemon-reload
    sudo systemctl enable zora.service

    echo ""
    warn "Service installed but NOT started yet."
    warn "Edit your .env first, then run:"
    warn "  sudo systemctl start zora"
    warn "  sudo systemctl status zora"
    warn "  journalctl -u zora -f   (live logs)"
else
    warn "No systemd found — skipping service setup."
    info "To start Zora manually:"
    echo "  cd $INSTALL_DIR"
    echo "  source venv/bin/activate"
    echo "  python main.py terminal    # interactive terminal"
    echo "  python main.py api         # REST API on :8000"
fi

# ── 6. Quick-start script ─────────────────────────────────────────────────────

cat > "$INSTALL_DIR/start.sh" << EOF
#!/usr/bin/env bash
# Quick-start: run Zora in terminal mode
cd "$INSTALL_DIR"
source venv/bin/activate
exec python main.py terminal
EOF
chmod +x "$INSTALL_DIR/start.sh"
info "Quick-start script: $INSTALL_DIR/start.sh"

# ── Done ──────────────────────────────────────────────────────────────────────

echo ""
info "Installation complete!"
echo ""
echo "  Next steps:"
echo "    1.  nano $INSTALL_DIR/.env       ← set GROQ_API_KEY"
echo "    2.  $INSTALL_DIR/start.sh        ← run terminal mode"
echo "    3.  sudo systemctl start zora    ← run as background service"
echo ""
