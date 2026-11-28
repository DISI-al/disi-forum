#!/usr/bin/env bash
# 隧道保活：cloudflared 进程活着但连接掉光时，自动重启
# 安装：sudo bash deploy/install-tunnel-watchdog.sh
set -euo pipefail

TUNNEL_ID=cd587107-1d99-4ef0-8c29-dff16e6167f2
BIN=/usr/local/bin/cloudflared

echo "== 1. 立刻重启一次隧道 =="
systemctl restart cloudflared
sleep 8
systemctl is-active cloudflared

echo
echo "== 2. 写入看门狗脚本 =="
cat > /usr/local/bin/tunnel-watchdog <<EOF
#!/usr/bin/env bash
# 由 systemd timer 每 60 秒调用：连接数为 0 就重启 cloudflared
set -u
INFO=\$($BIN tunnel info $TUNNEL_ID 2>&1)
if echo "\$INFO" | grep -q "does not have any active connection"; then
  logger -t tunnel-watchdog "no active connection, restarting cloudflared"
  systemctl restart cloudflared
  sleep 5
  logger -t tunnel-watchdog "after restart: \$(systemctl is-active cloudflared)"
fi
EOF
chmod +x /usr/local/bin/tunnel-watchdog

echo
echo "== 3. 写入 systemd 单元 =="
cat > /etc/systemd/system/tunnel-watchdog.service <<'EOF'
[Unit]
Description=Cloudflare tunnel watchdog
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/tunnel-watchdog
EOF

cat > /etc/systemd/system/tunnel-watchdog.timer <<'EOF'
[Unit]
Description=Run cloudflared watchdog every minute

[Timer]
OnBootSec=90
OnUnitActiveSec=60
AccuracySec=10

[Install]
WantedBy=timers.target
EOF

echo
echo "== 4. 加固 cloudflared unit（关闭自动更新、修正限流配置）=="
cp /etc/systemd/system/cloudflared.service "/etc/systemd/system/cloudflared.service.bak-$(date +%Y%m%d-%H%M%S)"
cat > /etc/systemd/system/cloudflared.service <<'EOF'
[Unit]
Description=Cloudflare Tunnel
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=/usr/local/bin/cloudflared tunnel --no-autoupdate --protocol http2 run disi-forum
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now tunnel-watchdog.timer >/dev/null 2>&1 || true
systemctl restart cloudflared

echo
echo "== 5. 状态 =="
sleep 8
systemctl is-active cloudflared
systemctl list-timers tunnel-watchdog.timer --no-pager | head -3
$BIN tunnel info "$TUNNEL_ID" 2>&1 | head -8
