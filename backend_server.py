"""王陽明釣蝦後台：看誰正在用程式、釣幾隻、賺多少。

部署到雲端（Render / Railway 等免費服務）後，把後台網址寫進
朋友程式資料夾裡的 backend_url.txt，朋友同意分享後就會自動回報。
本機測試：python backend_server.py，然後開 http://localhost:8000
"""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USERS = {}  # name -> {counts,total,profit,last_seen}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/report":
            self.send_response(404)
            self.end_headers()
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            name = str(data.get("name", "未知"))[:30]
            USERS[name] = {
                "counts": data.get("counts", {}),
                "total": int(data.get("total", 0)),
                "profit": int(data.get("profit", 0)),
                "last_seen": time.time(),
                "status": str(data.get("status", ""))[:20],
                "version": str(data.get("version", ""))[:20],
            }
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            self.send_response(400)
            self.end_headers()

    def do_GET(self):
        now = time.time()
        rows = ""
        for rank, (name, info) in enumerate(sorted(USERS.items(), key=lambda item: -item[1]['total']), 1):
            online = now - info["last_seen"] < 45
            counts = info["counts"]
            rows += (
                f"<tr><td>{rank}</td><td>{'🟢 ' + (info.get('status') or '使用中') if online else '⚪ 已離線'}</td>"
                f"<td>{name}</td>"
                f"<td>{counts.get('七彩龍蝦', 0)}</td>"
                f"<td>{counts.get('帝王蟹', 0)}</td>"
                f"<td>{counts.get('彩金魚', 0)}</td>"
                f"<td>${info['total']:,}</td>"
                f"<td>${info['profit']:+,}</td>"
                f"<td>{info.get('version', '')}</td></tr>"
            )
        if not rows:
            rows = '<tr><td colspan="9">還沒有人回報。朋友打開程式並同意分享後，這裡就會顯示。</td></tr>'
        html = f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="10">
<title>王陽明釣蝦後台</title>
<style>body{{background:#0e0a24;color:#f1efff;font-family:sans-serif;padding:24px}}
h1{{color:#ff7ae0}}table{{border-collapse:collapse;width:100%}}
th,td{{border:1px solid #4f46e5;padding:10px;text-align:left}}
th{{background:#221a4d}}</style></head><body>
<h1>🦐 王陽明釣蝦後台</h1>
<p>每 10 秒自動更新。只顯示同意分享的朋友。</p>
<table><tr><th>名次</th><th>狀態</th><th>名字</th><th>七彩龍蝦</th><th>帝王蟹</th>
<th>彩金魚</th><th>總價值</th><th>下注5000萬賺賠</th><th>版本</th></tr>{rows}</table>
</body></html>"""
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    print(f"後台啟動：http://localhost:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
