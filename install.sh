#!/usr/bin/env bash
# kb-scout installer — one command, no clone step for the common case.
#
#   ./install.sh                 install the CLI (uv → pipx → pip --user), no service
#   ./install.sh --systemd       also install a systemd unit (systemd --user when possible)
#   ./install.sh --print-mcp     print the MCP JSON snippet for your harness
#   ./install.sh --uninstall     remove the CLI and the unit
#
# Environment:
#   KB_ROOT   documents directory                [~/.kb]
#   KB_BIND   listen address for the service     [127.0.0.1]
#   KB_PORT   listen port                        [8117]
#   KB_TOKEN  write token for MCP kb_put over HTTP (optional; REST writes always need the header)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
KB_ROOT="${KB_ROOT:-$HOME/.kb}"
KB_BIND="${KB_BIND:-127.0.0.1}"
KB_PORT="${KB_PORT:-8117}"
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/kb-scout.service"

say() { printf '\033[1m== %s\033[0m\n' "$*"; }

install_cli() {
  say "installing kb-scout from $ROOT"
  if command -v uv >/dev/null 2>&1; then
    uv tool install --force "$ROOT"
  elif command -v pipx >/dev/null 2>&1; then
    pipx install --force "$ROOT"
  else
    python3 -m pip install --user --upgrade "$ROOT"
  fi
  command -v kb-scout >/dev/null 2>&1 || {
    echo "kb-scout is not on PATH; add ~/.local/bin to PATH" >&2
    exit 1
  }
  say "installed: $(command -v kb-scout) ($(kb-scout --version))"
  cat <<NEXT
Next:
  export KB_ROOT=$KB_ROOT          # your markdown tree (default ~/.kb)
  kb-scout reindex                   # build the index
  kb-scout search "your terms"       # verify
  kb-scout serve                     # MCP + REST + dashboard on :$KB_PORT
NEXT
}

print_mcp() {
  printf '{"mcpServers":{"kb":{"command":"%s","args":["--root","%s","mcp"]}}}\n' \
    "$(command -v kb-scout 2>/dev/null || echo kb-scout)" "$KB_ROOT"
}

install_unit() {
  command -v systemctl >/dev/null 2>&1 || { echo "systemctl not found; skipping the unit" >&2; return; }
  say "installing systemd user unit -> $UNIT"
  mkdir -p "$(dirname "$UNIT")"
  cat > "$UNIT" <<UNIT_EOF
[Unit]
Description=kb-scout — markdown knowledge base (MCP stdio + HTTP)
After=network-online.target

[Service]
Type=simple
Environment=KB_ROOT=$KB_ROOT
ExecStart=$(command -v kb-scout) --root $KB_ROOT serve --bind $KB_BIND --port $KB_PORT --quiet
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
UNIT_EOF
  systemctl --user daemon-reload
  systemctl --user enable --now kb-scout.service
  if ! loginctl show-user "$(id -un)" -p Linger 2>/dev/null | grep -q "Linger=yes"; then
    echo "note: enable lingering so the service survives logout:  sudo loginctl enable-linger $(id -un)"
  fi
  say "serving http://$KB_BIND:$KB_PORT/ (KB_ROOT=$KB_ROOT)"
}

uninstall() {
  say "removing kb-scout"
  systemctl --user disable --now kb-scout.service 2>/dev/null || true
  rm -f "$UNIT"
  if command -v uv >/dev/null 2>&1; then uv tool uninstall kb-scout 2>/dev/null || true
  elif command -v pipx >/dev/null 2>&1; then pipx uninstall kb-scout 2>/dev/null || true
  else python3 -m pip uninstall -y kb-scout 2>/dev/null || true; fi
}

case "${1:-}" in
  --print-mcp) print_mcp ;;
  --uninstall) uninstall ;;
  --systemd)   install_cli; install_unit ;;
  "")          install_cli ;;
  *)           sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
