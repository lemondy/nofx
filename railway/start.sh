#!/bin/sh
set -eu

# Railway sets the PORT environment variable
export PORT="${PORT:-8080}"
echo "🚀 Starting Qora on port ${PORT}..."

# Refuse to boot with ephemeral keys: regenerating keys on restart permanently
# breaks decryption of stored API credentials and invalidates all JWT sessions.
missing=""
[ -n "${RSA_PRIVATE_KEY:-}" ] || missing="${missing} RSA_PRIVATE_KEY"
[ -n "${DATA_ENCRYPTION_KEY:-}" ] || missing="${missing} DATA_ENCRYPTION_KEY"
[ -n "${JWT_SECRET:-}" ] || missing="${missing} JWT_SECRET"
if [ -n "${missing}" ]; then
    echo "❌ Missing required persistent environment variable(s):${missing}" >&2
    echo "   Configure them in Railway Variables before starting Qora." >&2
    exit 1
fi

BIN="/app/qora"
if [ ! -x "${BIN}" ]; then
    BIN="/app/nofx"
fi

# Generate nginx config
cat > /etc/nginx/http.d/default.conf << NGINX_EOF
server {
    listen ${PORT};
    server_name _;
    root /usr/share/nginx/html;
    index index.html;
    gzip on;
    gzip_types text/plain text/css application/json application/javascript;

    location / {
        try_files \$uri \$uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8081/api/;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_connect_timeout 300s;
        proxy_send_timeout 300s;
        proxy_read_timeout 300s;
    }

    location = /health {
        proxy_pass http://127.0.0.1:8081/api/health;
        proxy_connect_timeout 3s;
        proxy_read_timeout 3s;
        access_log off;
    }
}
NGINX_EOF

# Start backend (port 8081)
API_SERVER_PORT=8081 "${BIN}" &
BACKEND_PID=$!

# Start nginx in foreground mode so its lifecycle is directly supervised
nginx -g 'daemon off;' &
NGINX_PID=$!

cleanup() {
    kill -TERM "${BACKEND_PID}" "${NGINX_PID}" 2>/dev/null || true
    wait "${BACKEND_PID}" 2>/dev/null || true
    wait "${NGINX_PID}" 2>/dev/null || true
}
trap 'cleanup; exit 143' TERM INT

echo "✅ Qora started (backend pid=${BACKEND_PID}, nginx pid=${NGINX_PID})"

# Supervise both children: if either exits, tear down the other and fail fast
# so the container platform restarts the unhealthy container.
while kill -0 "${BACKEND_PID}" 2>/dev/null && kill -0 "${NGINX_PID}" 2>/dev/null; do
    sleep 2
done

echo "❌ Supervised child exited (backend/nginx); shutting down container." >&2
cleanup
exit 1
