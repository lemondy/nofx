#!/usr/bin/env bash
# Opt-in helper to expose Qora's Go API on LAN / Tailscale for the native mobile apps
# and advertise `_qora._tcp.` via macOS Bonjour (`dns-sd`) for auto-discovery.
#
# Default `./start-web.sh` and `./nofx` remain bound strictly to 127.0.0.1.
# Usage:
#   ./scripts/start-mobile-lan.sh              # bind 0.0.0.0:8080 + Bonjour
#   ./scripts/start-mobile-lan.sh 100.x.y.z    # bind specific IP (e.g. Tailscale)
#   QORA_BACKEND_PORT=18080 ./scripts/start-mobile-lan.sh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BIND_HOST="${1:-0.0.0.0}"
PORT="${QORA_BACKEND_PORT:-${NOFX_BACKEND_PORT:-${API_SERVER_PORT:-8080}}}"
BIN="${ROOT_DIR}/qora"
if [ ! -x "${BIN}" ]; then
    BIN="${ROOT_DIR}/nofx"
fi

if [ ! -x "${BIN}" ]; then
    echo "❌ 未找到可执行文件，请先在项目根目录执行: make build" >&2
    exit 1
fi

LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
LOCAL_HOST="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
TS_IP="$(ifconfig 2>/dev/null | awk '/utun/{f=1} f && /inet 100\./{print $2; exit}' || true)"

echo "📱 Qora Mobile LAN/Tailscale 启动器"
echo "   监听地址: ${BIND_HOST}:${PORT}"
[ -n "${LOCAL_HOST}" ] && echo "   mDNS 域名 URL (Android/iOS 推荐): http://${LOCAL_HOST}.local:${PORT}"
[ -n "${LAN_IP}" ] && echo "   局域网 IP URL: http://${LAN_IP}:${PORT}"
[ -n "${TS_IP}" ] && echo "   Tailscale URL: http://${TS_IP}:${PORT}"
echo "   提示: 手机登录使用你 PC/Mac 上 Qora 的邮箱与密码；按 Ctrl+C 停止。"
echo ""

DNSSD_PID=""
cleanup() {
    if [ -n "${DNSSD_PID}" ] && kill -0 "${DNSSD_PID}" 2>/dev/null; then
        kill "${DNSSD_PID}" 2>/dev/null || true
    fi
}
trap cleanup INT TERM EXIT

if command -v dns-sd >/dev/null 2>&1; then
    SVC_NAME="Qora-$(scutil --get ComputerName 2>/dev/null || hostname -s)"
    dns-sd -R "${SVC_NAME}" _qora._tcp local "${PORT}" "path=/api/health" >/dev/null 2>&1 &
    DNSSD_PID=$!
    echo "📡 Bonjour 广播已开启: _qora._tcp.local (${SVC_NAME})"
fi

if curl -sf --noproxy '*' "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
    echo "ℹ️  检测到 ${PORT} 端口已有运行中的 Qora 后端；请确认其 API_SERVER_HOST 非 127.0.0.1 才能供手机访问。"
    echo "   正在维持 Bonjour 广播（Ctrl+C 退出）..."
    if [ -n "${DNSSD_PID}" ]; then
        wait "${DNSSD_PID}"
    fi
    exit 0
fi

cd "${ROOT_DIR}"
API_SERVER_HOST="${BIND_HOST}" API_SERVER_PORT="${PORT}" exec "${BIN}"
