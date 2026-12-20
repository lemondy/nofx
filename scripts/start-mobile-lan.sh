#!/usr/bin/env bash
# Safe LAN/Tailscale exposure + Bonjour (`_qora._tcp.`) helper for Qora Mobile.
#
# Safety invariant:
#   NEVER launch a second ./nofx (or ./qora) backend while another instance
#   (e.g. Qora.app on 127.0.0.1:18080) is already running — running two backends
#   causes Telegram Bot Token 409 conflicts AND duplicate live-order risk on data.db.
#
# Behavior:
#   - If Qora.app / another Qora backend is already running on localhost:
#       Start a lightweight Python /api/* reverse proxy on BIND_HOST:PORT
#       forwarding to the existing instance + advertise Bonjour `_qora._tcp.`.
#   - If NO Qora backend is running:
#       Start a single Qora backend bound to BIND_HOST:PORT + advertise Bonjour.
#
# Usage:
#   ./scripts/start-mobile-lan.sh              # auto-proxy if Qora.app runs, else start on 0.0.0.0:8080
#   ./scripts/start-mobile-lan.sh 100.x.y.z    # bind specific IP (e.g. Tailscale)
#   QORA_BACKEND_PORT=18081 ./scripts/start-mobile-lan.sh

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BIND_HOST="${1:-0.0.0.0}"
PORT="${QORA_BACKEND_PORT:-${NOFX_BACKEND_PORT:-${API_SERVER_PORT:-8080}}}"

BIN="${ROOT_DIR}/qora"
if [ ! -x "${BIN}" ]; then
    BIN="${ROOT_DIR}/nofx"
fi

LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
LOCAL_HOST="$(scutil --get LocalHostName 2>/dev/null || hostname -s)"
TS_IP="$(ifconfig 2>/dev/null | awk '/utun/{f=1} f && /inet 100\./{print $2; exit}' || true)"

print_urls() {
    local p="$1"
    echo "   监听地址: ${BIND_HOST}:${p}"
    if [ -n "${LOCAL_HOST}" ]; then
        echo "   mDNS 域名 URL (Android/iOS 推荐): http://${LOCAL_HOST}.local:${p}"
    fi
    if [ -n "${LAN_IP}" ]; then
        echo "   局域网 IP URL (iOS): http://${LAN_IP}:${p}"
    fi
    if [ -n "${TS_IP}" ]; then
        echo "   Tailscale URL: http://${TS_IP}:${p}"
    fi
}

detect_running_backend_port() {
    # 1. Qora.app managed desktop backend (data/nofx_desktop.pid + .port)
    local dpid_file="${ROOT_DIR}/data/nofx_desktop.pid"
    local dport_file="${ROOT_DIR}/data/nofx_desktop.port"
    if [ -f "${dpid_file}" ] && [ -f "${dport_file}" ]; then
        local dpid dport
        dpid="$(tr -d '[:space:]' < "${dpid_file}" || true)"
        dport="$(tr -d '[:space:]' < "${dport_file}" || true)"
        if [ -n "${dpid}" ] && kill -0 "${dpid}" 2>/dev/null && [ -n "${dport}" ]; then
            if curl -sf --noproxy '*' "http://127.0.0.1:${dport}/api/health" >/dev/null 2>&1; then
                echo "${dport}"
                return 0
            fi
        fi
    fi

    # 2. CLI PID file (data/nofx.pid)
    local cpid_file="${ROOT_DIR}/data/nofx.pid"
    if [ -f "${cpid_file}" ]; then
        local cpid
        cpid="$(tr -d '[:space:]' < "${cpid_file}" || true)"
        if [ -n "${cpid}" ] && kill -0 "${cpid}" 2>/dev/null; then
            if curl -sf --noproxy '*' "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
                echo "${PORT}"
                return 0
            fi
            echo "unknown"
            return 0
        fi
    fi

    # 3. Direct health check on target port
    if curl -sf --noproxy '*' "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
        echo "${PORT}"
        return 0
    fi

    # 4. Process scan guard — refuse to double-start even if port is non-default
    if pgrep -x nofx >/dev/null 2>&1 || pgrep -x qora >/dev/null 2>&1; then
        echo "unknown"
        return 0
    fi

    return 1
}

DNSSD_PID=""
cleanup() {
    if [ -n "${DNSSD_PID}" ] && kill -0 "${DNSSD_PID}" 2>/dev/null; then
        kill "${DNSSD_PID}" 2>/dev/null || true
    fi
}
trap cleanup INT TERM EXIT

start_bonjour() {
    local advertise_port="$1"
    if command -v dns-sd >/dev/null 2>&1; then
        local svc_name="Qora-$(scutil --get ComputerName 2>/dev/null || hostname -s)"
        local host_txt=""
        if [ -n "${LOCAL_HOST}" ]; then
            host_txt="host=${LOCAL_HOST}.local"
        fi
        if [ -n "${host_txt}" ]; then
            dns-sd -R "${svc_name}" _qora._tcp local "${advertise_port}" "${host_txt}" >/dev/null 2>&1 &
        else
            dns-sd -R "${svc_name}" _qora._tcp local "${advertise_port}" >/dev/null 2>&1 &
        fi
        DNSSD_PID=$!
        echo "📡 Bonjour 广播已开启: _qora._tcp.local (${svc_name} -> :${advertise_port}${host_txt:+, ${host_txt}})"
    fi
}

echo "📱 Qora Mobile LAN/Tailscale 启动器"

if EXISTING_PORT="$(detect_running_backend_port)"; then
    if [ "${EXISTING_PORT}" = "unknown" ]; then
        echo "⚠️  检测到本机已有 Qora/nofx 后台进程在运行，但无法确定其端口。" >&2
        echo "   为避免 Telegram Bot Token 冲突和重复下单风险，已拒绝启动第二个实例。" >&2
        echo "   请先确认运行中的端口，或关闭旧实例后再重试。" >&2
        exit 1
    fi

    if [ "${EXISTING_PORT}" = "${PORT}" ]; then
        PORT="$((PORT + 1))"
    fi

    echo "✅ 检测到本机已有运行中的 Qora 后端: http://127.0.0.1:${EXISTING_PORT}"
    echo "   为避免 Telegram Token 冲突与重复下单，不启动第二个后端；改为启动安全 /api/* 反向代理。"
    print_urls "${PORT}"
    start_bonjour "${PORT}"
    echo "   按 Ctrl+C 停止代理与 Bonjour 广播（不会关闭原 Qora.app / 后端）。"
    echo ""

    python3 - "${BIND_HOST}" "${PORT}" "http://127.0.0.1:${EXISTING_PORT}" <<'PY'
import http.client
import http.server
import socketserver
import sys
import urllib.parse

bind_host = sys.argv[1]
listen_port = int(sys.argv[2])
upstream = urllib.parse.urlparse(sys.argv[3])
up_host = upstream.hostname or "127.0.0.1"
up_port = upstream.port or 18080

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
}

class ThreadedHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

class QoraAPIProxy(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Quiet normal polling noise; errors are still written to stderr.
        return

    def _forward(self):
        if not (self.path == "/api" or self.path.startswith("/api/") or self.path.startswith("/api?")):
            body = b'{"error":"only /api/* endpoints are proxied"}'
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        length = int(self.headers.get("Content-Length") or "0")
        req_body = self.rfile.read(length) if length > 0 else None
        fwd_headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in HOP_BY_HOP
        }
        fwd_headers["Host"] = f"{up_host}:{up_port}"
        if req_body is not None:
            fwd_headers["Content-Length"] = str(len(req_body))

        conn = http.client.HTTPConnection(up_host, up_port, timeout=30)
        try:
            conn.request(self.command, self.path, body=req_body, headers=fwd_headers)
            resp = conn.getresponse()
            data = resp.read()
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() in HOP_BY_HOP:
                    continue
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except Exception as exc:
            err = f'{{"error":"upstream unavailable: {exc}"}}'.encode("utf-8")
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
        finally:
            conn.close()

    def do_GET(self): self._forward()
    def do_POST(self): self._forward()
    def do_PUT(self): self._forward()
    def do_DELETE(self): self._forward()
    def do_OPTIONS(self): self._forward()
    def do_HEAD(self): self._forward()

server = ThreadedHTTPServer((bind_host, listen_port), QoraAPIProxy)
try:
    server.serve_forever()
except KeyboardInterrupt:
    pass
PY
    exit 0
fi

if [ ! -x "${BIN}" ]; then
    echo "❌ 未找到可执行文件，请先在项目根目录执行: make build" >&2
    exit 1
fi

print_urls "${PORT}"
start_bonjour "${PORT}"
echo "   提示: 手机登录使用你 PC/Mac 上 Qora 的邮箱与密码；按 Ctrl+C 停止。"
echo ""

cd "${ROOT_DIR}"
API_SERVER_HOST="${BIND_HOST}" API_SERVER_PORT="${PORT}" "${BIN}"
