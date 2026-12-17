#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
ICON_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/autostart"

LAUNCHER_PATH="${BIN_DIR}/usage-analyzer"
DESKTOP_PATH="${APP_DIR}/usage-analyzer.desktop"
ICON_DEST="${ICON_DIR}/usage-analyzer.svg"
AUTOSTART_PATH="${AUTOSTART_DIR}/usage-analyzer.desktop"

ENABLE_AUTOSTART=0
UNINSTALL=0

for arg in "$@"; do
    case "${arg}" in
        --autostart)
            ENABLE_AUTOSTART=1
            ;;
        --uninstall)
            UNINSTALL=1
            ;;
        -h|--help)
            cat <<EOF
Usage: ./install.sh [--autostart | --uninstall]

Options:
  --autostart   Also enable XDG autostart on KDE Plasma login
  --uninstall   Remove installed launcher, desktop entry, icon, and autostart
EOF
            exit 0
            ;;
        *)
            echo "Unknown argument: ${arg}" >&2
            exit 1
            ;;
    esac
done

if [[ "${UNINSTALL}" -eq 1 ]]; then
    rm -f "${LAUNCHER_PATH}" "${DESKTOP_PATH}" "${ICON_DEST}" "${AUTOSTART_PATH}"
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
    fi
    echo "Uninstalled usage-analyzer."
    exit 0
fi

mkdir -p "${BIN_DIR}" "${APP_DIR}" "${ICON_DIR}"

cat > "${LAUNCHER_PATH}" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}\${PYTHONPATH:+:\${PYTHONPATH}}"
exec /usr/bin/python3 -m usage_analyzer "\$@"
EOF
chmod +x "${LAUNCHER_PATH}"

cp "${REPO_DIR}/icons/usage-analyzer.svg" "${ICON_DEST}"

cat > "${DESKTOP_PATH}" <<EOF
[Desktop Entry]
Type=Application
Name=AI Usage Analyzer
Comment=System tray monitor for Antigravity and Claude Code usage limits
Exec=${LAUNCHER_PATH}
Icon=usage-analyzer
Terminal=false
Categories=Utility;System;Monitor;
StartupNotify=false
EOF

if [[ "${ENABLE_AUTOSTART}" -eq 1 ]]; then
    mkdir -p "${AUTOSTART_DIR}"
    cat > "${AUTOSTART_PATH}" <<EOF
[Desktop Entry]
Type=Application
Name=AI Usage Analyzer
Comment=System tray monitor for Antigravity and Claude Code usage limits
Exec=${LAUNCHER_PATH}
Icon=usage-analyzer
Terminal=false
Categories=Utility;System;Monitor;
StartupNotify=false
X-KDE-autostart-after=panel
EOF
    echo "Enabled autostart at ${AUTOSTART_PATH}"
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_DIR}" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -f -t "${HOME}/.local/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "Installed launcher: ${LAUNCHER_PATH}"
echo "Installed desktop entry: ${DESKTOP_PATH}"
echo "Installed icon: ${ICON_DEST}"
echo "Run 'usage-analyzer &' or launch 'AI Usage Analyzer' from your KDE Application Launcher."
