#!/usr/bin/env bash
# 把 cloudflared 切到 HTTP/2 协议（QUIC 在 NAT 环境容易反复超时），并加自动重启
set -euo pipefail

UNIT=/etc/systemd/system/cloudflared.service
echo "== 备份 =="
cp "$UNIT" "$UNIT.bak-$(date +%Y%m%d-%H%M%S)"
echo "ok"

cat > "$UNIT" <<'EOF'
[Unit]
Description=Cloudflare Tunnel
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/local/bin/cloudflared tunnel --protocol http2 run disi-forum
Restart=always
RestartSec=5
StartLimitIntervalSec=0

[Install]
WantedBy=multi-user.target
EOF

echo "== 重载并重启 =="
systemctl daemon-reload
systemctl restart cloudflared
sleep 8
systemctl is-active cloudflared
journalctl -u cloudflared -n 12 --no-pager | tail -12
