#!/usr/bin/env bash
echo "===== 1. 服务状态 ====="
for s in disi-forum nginx cloudflared; do
  printf '%-12s %s  %s\n' "$s" "$(systemctl is-active $s)" "$(systemctl show -p ActiveEnterTimestamp --value $s)"
done

echo
echo "===== 2. tunnel 配置 ====="
cat /root/.cloudflared/config.yml

echo
echo "===== 3. 已注册连接 ====="
journalctl -u cloudflared --since "-3 days" --no-pager 2>/dev/null | grep -c "Registered tunnel connection" || true
journalctl -u cloudflared -n 20 --no-pager 2>/dev/null | tail -20

echo
echo "===== 4. tunnel info ====="
/usr/local/bin/cloudflared tunnel info cd587107-1d99-4ef0-8c29-dff16e6167f2 2>&1 | head -20

echo
echo "===== 5. 本机 vhost ====="
for h in disi-al.com forum.disi-al.com insist.disi-al.com; do
  printf '%-24s ' "$h"
  curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 -H "Host: $h" --noproxy '*' http://127.0.0.1/
done

echo
echo "===== 6. 出口网络 ====="
ping -c 2 -W 2 1.1.1.1 2>&1 | tail -2
echo "--- 到 Cloudflare 边缘 TCP 7844 ---"
timeout 5 bash -c 'cat < /dev/null > /dev/tcp/198.41.192.7/7844' && echo "TCP 7844 OK" || echo "TCP 7844 失败"
