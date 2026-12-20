#!/usr/bin/env bash
set -euo pipefail

# ═══════════════════════════════════════════════════════════════════════
# NOFX 本地网页版服务管理脚本（macOS / Linux 原生运行，非 Docker）
# 同时支持：
#   ./start-web.sh start [--build]   启动后端+托管网页版 (http://127.0.0.1:8080)
#   ./start-web.sh dev               启动后端(8080) + Vite 前端热更新(3000)
#   ./start-web.sh stop              优雅停止本地服务
#   ./start-web.sh restart [--build] 重启本地网页服务
#   ./start-web.sh status            查看运行状态与健康检查
#   ./start-web.sh logs              实时查看当日运行日志
#   ./start-web.sh open              在默认浏览器中打开网页界面
# ═══════════════════════════════════════════════════════════════════════

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${ROOT_DIR}"

PID_FILE="${ROOT_DIR}/data/nofx.pid"
STDOUT_LOG="${ROOT_DIR}/data/nofx_stdout.log"

read_port() {
    local p=""
    if [ -f ".env" ]; then
        p=$(grep -E '^API_SERVER_PORT=' .env 2>/dev/null | head -n1 | cut -d'=' -f2- | tr -d "\"' ")
        if [ -z "$p" ]; then
            p=$(grep -E '^NOFX_BACKEND_PORT=' .env 2>/dev/null | head -n1 | cut -d'=' -f2- | tr -d "\"' ")
        fi
    fi
    echo "${p:-8080}"
}

read_frontend_port() {
    local p=""
    if [ -f ".env" ]; then
        p=$(grep -E '^NOFX_FRONTEND_PORT=' .env 2>/dev/null | head -n1 | cut -d'=' -f2- | tr -d "\"' ")
    fi
    echo "${p:-3000}"
}

ensure_dirs() {
    mkdir -p "${ROOT_DIR}/data"
}

is_pid_running() {
    local pid="$1"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

read_pid() {
    if [ -f "${PID_FILE}" ]; then
        tr -d '[:space:]' < "${PID_FILE}"
    fi
}

build_artifacts() {
    local force="${1:-false}"
    if [ "$force" = "true" ] || [ ! -x "${ROOT_DIR}/nofx" ]; then
        echo "🔨 编译 Go 后端 -> ./nofx"
        go build -o "${ROOT_DIR}/nofx" .
    fi
    if [ "$force" = "true" ] || [ ! -f "${ROOT_DIR}/web/dist/index.html" ]; then
        echo "🔨 构建前端静态资源 -> ./web/dist"
        (cd "${ROOT_DIR}/web" && npm run build)
    fi
}

wait_healthy() {
    local port="$1"
    local url="http://127.0.0.1:${port}/api/health"
    local i=0
    while [ $i -lt 60 ]; do
        if curl -sf --noproxy '*' "$url" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.25
        i=$((i + 1))
    done
    return 1
}

cmd_start() {
    local force_build="false"
    if [ "${1:-}" = "--build" ]; then
        force_build="true"
    fi

    ensure_dirs
    local port
    port="$(read_port)"

    local existing_pid
    existing_pid="$(read_pid)"
    if is_pid_running "${existing_pid}"; then
        echo "✅ Qora 已在运行 (PID ${existing_pid})，访问: http://127.0.0.1:${port}"
        return 0
    fi
    if curl -sf --noproxy '*' "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
        echo "✅ 检测到 127.0.0.1:${port} 已有 Qora 服务运行，访问: http://127.0.0.1:${port}"
        return 0
    fi

    build_artifacts "${force_build}"

    echo "🚀 启动 Qora 本地网页服务 (127.0.0.1:${port})..."
    API_SERVER_HOST="${API_SERVER_HOST:-127.0.0.1}" nohup "${ROOT_DIR}/nofx" >> "${STDOUT_LOG}" 2>&1 &
    local new_pid=$!
    echo "${new_pid}" > "${PID_FILE}"

    if wait_healthy "${port}"; then
        echo "✅ 启动成功 (PID ${new_pid})"
        echo "🌐 网页访问地址: http://127.0.0.1:${port}"
        echo "📱 如需桌面客户端，也可双击或执行: open \"${ROOT_DIR}/Qora.app\""
    else
        echo "⚠️  服务正在启动或未在 15s 内就绪，请查看日志: ${STDOUT_LOG}"
    fi
}

cmd_stop() {
    local pid
    pid="$(read_pid)"
    if ! is_pid_running "${pid}"; then
        rm -f "${PID_FILE}"
        echo "ℹ️  没有发现 PID 文件记录的运行中 Qora 进程"
        return 0
    fi

    echo "⏹ 正在优雅停止 Qora (PID ${pid})..."
    kill -TERM "${pid}" 2>/dev/null || true
    local i=0
    while is_pid_running "${pid}" && [ $i -lt 50 ]; do
        sleep 0.2
        i=$((i + 1))
    done
    if is_pid_running "${pid}"; then
        echo "⚠️  优雅退出超时，强制结束 (PID ${pid})"
        kill -KILL "${pid}" 2>/dev/null || true
    fi
    rm -f "${PID_FILE}"
    echo "✅ Qora 已停止"
}

cmd_dev() {
    ensure_dirs
    local port fport
    port="$(read_port)"
    fport="$(read_frontend_port)"

    if [ ! -x "${ROOT_DIR}/nofx" ]; then
        echo "🔨 编译 Go 后端..."
        go build -o "${ROOT_DIR}/nofx" .
    fi

    local started_backend="false"
    local backend_pid=""
    if curl -sf --noproxy '*' "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
        echo "✅ 复用已运行的后端 http://127.0.0.1:${port}"
    else
        echo "🚀 启动 Go 后端 (127.0.0.1:${port})..."
        API_SERVER_HOST="${API_SERVER_HOST:-127.0.0.1}" "${ROOT_DIR}/nofx" >> "${STDOUT_LOG}" 2>&1 &
        backend_pid=$!
        echo "${backend_pid}" > "${PID_FILE}"
        started_backend="true"
        wait_healthy "${port}" || true
    fi

    cleanup_dev() {
        if [ "${started_backend}" = "true" ] && [ -n "${backend_pid}" ] && is_pid_running "${backend_pid}"; then
            echo ""
            echo "⏹ 正在关闭开发模式后端 (PID ${backend_pid})..."
            kill -TERM "${backend_pid}" 2>/dev/null || true
            wait "${backend_pid}" 2>/dev/null || true
            rm -f "${PID_FILE}"
        fi
    }
    trap cleanup_dev INT TERM EXIT

    echo "🌐 启动 Vite 前端开发服务: http://127.0.0.1:${fport} (代理 /api -> 127.0.0.1:${port})"
    (cd "${ROOT_DIR}/web" && QORA_BACKEND_PORT="${port}" QORA_FRONTEND_PORT="${fport}" npm run dev -- --port "${fport}")
}

cmd_status() {
    local port
    port="$(read_port)"
    local pid
    pid="$(read_pid)"

    if is_pid_running "${pid}"; then
        echo "● 托管进程运行中: PID ${pid}"
    else
        echo "○ 托管 PID 文件无活动进程"
    fi

    if curl -sf --noproxy '*' "http://127.0.0.1:${port}/api/health"; then
        echo ""
        echo "✅ 网页服务可访问: http://127.0.0.1:${port}"
    else
        echo "❌ http://127.0.0.1:${port}/api/health 未响应"
    fi

    if [ -d "${ROOT_DIR}/Qora.app" ]; then
        echo "📱 macOS 客户端已就绪: ${ROOT_DIR}/Qora.app"
    fi
}

cmd_logs() {
    local today_log="${ROOT_DIR}/data/nofx_$(date +%Y-%m-%d).log"
    if [ -f "${today_log}" ]; then
        tail -f "${today_log}"
    else
        tail -f "${STDOUT_LOG}"
    fi
}

cmd_open() {
    local port
    port="$(read_port)"
    if ! curl -sf --noproxy '*' "http://127.0.0.1:${port}/api/health" >/dev/null 2>&1; then
        cmd_start
    fi
    open "http://127.0.0.1:${port}"
}

case "${1:-start}" in
    start)
        cmd_start "${2:-}"
        ;;
    stop)
        cmd_stop
        ;;
    restart)
        cmd_stop
        cmd_start "${2:-}"
        ;;
    dev)
        cmd_dev
        ;;
    status)
        cmd_status
        ;;
    logs)
        cmd_logs
        ;;
    open)
        cmd_open
        ;;
    help|--help|-h)
        echo "用法: ./start-web.sh [start [--build]|dev|stop|restart [--build]|status|logs|open]"
        ;;
    *)
        echo "未知命令: $1"
        echo "用法: ./start-web.sh [start [--build]|dev|stop|restart [--build]|status|logs|open]"
        exit 1
        ;;
esac
