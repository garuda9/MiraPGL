"""Flicker-free live monitor for the AI Digest Village 3D Character Library.

Polls ubuntu@kite-bot silently in the background every 5 seconds and serves
a JSON API at /api/status. The browser updates ONLY changed elements via
fetch() — zero full-page reload, zero flashing.
"""
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

KEY = os.environ.get("MYRAPGL_SSH_KEY", "")
HOST = os.environ.get("MYRAPGL_SSH_HOST", "")
LOCAL_DIR = Path(
    os.environ.get(
        "MYRAPGL_CACHE_DIR",
        str(Path(__file__).resolve().parent / "cc0_catalog" / "live_cache"),
    )
)
LOCAL_DIR.mkdir(parents=True, exist_ok=True)

CAST = ["opus5", "gemini", "fable5", "opus48", "terra", "luna", "v32"]
STATE = {"updated": "starting...", "blends": [], "pngs": [], "blender_ps": "checking...", "error": "", "ver": 0}


def poll_loop():
    while True:
        try:
            cmd = (
                "ls -1 ~/village_characters_cc0/cast/*/*.blend 2>/dev/null; "
                "echo '---PNG---'; "
                "ls -1 ~/village_characters_cc0/cast/_showcase*/*.png 2>/dev/null; "
                "echo '---PS---'; "
                "ps aux | grep blender | grep -v grep | head -n 2"
            )
            p = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-i", KEY, HOST, cmd],
                capture_output=True, text=True, timeout=20,
            )
            if p.returncode == 0:
                parts = p.stdout.split("---PNG---")
                blends = sorted(set(Path(x.strip()).name for x in parts[0].splitlines() if x.strip().endswith(".blend")))
                rest = parts[1].split("---PS---") if len(parts) > 1 else ["", ""]
                png_paths = [x.strip() for x in rest[0].splitlines() if x.strip().endswith(".png")]
                pngs = sorted(set(Path(x).name for x in png_paths))
                ps_txt = (rest[1].strip() if len(rest) > 1 else "") or "idle"

                changed = (blends != STATE["blends"]) or (pngs != STATE["pngs"]) or (ps_txt != STATE["blender_ps"])
                STATE["blends"] = blends
                STATE["pngs"] = pngs
                STATE["blender_ps"] = ps_txt
                STATE["error"] = ""
                STATE["updated"] = time.strftime("%H:%M:%S")

                for remote_p in png_paths:
                    name = Path(remote_p).name
                    local_p = LOCAL_DIR / name
                    if not local_p.exists():
                        subprocess.run(
                            ["scp", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-i", KEY,
                             f"{HOST}:{remote_p}", str(local_p)],
                            capture_output=True, timeout=25,
                        )
                        changed = True
                if changed:
                    STATE["ver"] += 1
            else:
                STATE["error"] = p.stderr.strip()[:200]
        except Exception as e:
            STATE["error"] = str(e)[:200]
        time.sleep(5)


def build_status():
    cards = []
    for cid in CAST:
        imgs = []
        for ic in (f"{cid}_male.png", f"{cid}_lady.png", f"{cid}_front.png"):
            lp = LOCAL_DIR / ic
            if lp.exists():
                imgs.append({"name": ic, "mtime": int(lp.stat().st_mtime)})
        cards.append({
            "id": cid,
            "male": f"{cid}_male.blend" in STATE["blends"],
            "lady": f"{cid}_lady.blend" in STATE["blends"],
            "imgs": imgs,
        })
    return {
        "updated": STATE["updated"],
        "ver": STATE["ver"],
        "blend_count": len(STATE["blends"]),
        "png_count": len(STATE["pngs"]),
        "blender_ps": STATE["blender_ps"],
        "error": STATE["error"],
        "cards": cards,
    }


PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Live Character Build Monitor (No-Flicker)</title>
<style>
  body { font-family: system-ui, sans-serif; background:#0b1120; color:#e2e8f0; margin:20px; }
  h1 { color:#38bdf8; margin:0 0 6px; font-size:22px; }
  .meta { color:#94a3b8; font-size:13px; margin-bottom:14px; }
  .ps { background:#0f172a; border:1px solid #1e293b; border-radius:8px; padding:8px 12px; font-family:monospace; font-size:12px; color:#a7f3d0; margin-bottom:14px; white-space:pre-wrap; }
  .err { background:#450a0a; border:1px solid #dc2626; color:#fca5a5; padding:8px 12px; border-radius:8px; margin-bottom:12px; font-size:12px; display:none; }
  .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(310px,1fr)); gap:12px; }
  .card { background:#0f172a; border:1px solid #1e293b; border-radius:10px; padding:12px; }
  .head { display:flex; align-items:center; gap:8px; margin-bottom:10px; }
  .pill { background:#1e293b; color:#94a3b8; font-size:11px; padding:2px 8px; border-radius:999px; font-weight:600; }
  .pill.ok { background:#052e16; color:#4ade80; border:1px solid #16a34a; }
  .thumbs { display:flex; gap:8px; flex-wrap:wrap; }
  .thumb { text-align:center; font-size:11px; color:#cbd5e1; }
  .thumb img { width:140px; height:160px; object-fit:cover; border-radius:6px; border:1px solid #334155; display:block; margin-bottom:4px; }
  .empty { color:#64748b; font-size:12px; padding:16px 0; }
</style>
</head>
<body>
  <h1>Live 3D Character Monitor (Silent Background Updates)</h1>
  <div id="meta" class="meta">Loading...</div>
  <div id="err" class="err"></div>
  <div id="ps" class="ps">Checking Blender process...</div>
  <div id="grid" class="grid"></div>

<script>
let lastSig = "";

function makeCard(c) {
  const el = document.createElement('div');
  el.className = 'card';
  el.dataset.id = c.id;
  el.innerHTML =
    '<div class="head"><strong>' + c.id.toUpperCase() + '</strong>' +
    '<span class="pill ' + (c.male ? 'ok' : '') + '">Male ' + (c.male ? '✓' : '…') + '</span>' +
    '<span class="pill ' + (c.lady ? 'ok' : '') + '">Lady ' + (c.lady ? '✓' : '…') + '</span></div>' +
    '<div class="thumbs">' +
    (c.imgs.length
      ? c.imgs.map(im => '<div class="thumb"><img src="/img/' + im.name + '?t=' + im.mtime + '"><span>' + im.name + '</span></div>').join('')
      : '<div class="empty">Waiting for render...</div>') +
    '</div>';
  return el;
}

async function poll() {
  try {
    const r = await fetch('/api/status', { cache: 'no-store' });
    const d = await r.json();
    document.getElementById('meta').innerHTML =
      'Last check: <b>' + d.updated + '</b> &middot; .blend files: <b>' + d.blend_count +
      '</b> &middot; PNG renders: <b>' + d.png_count +
      '</b> &middot; Source: <code>configured MYRAPGL_SSH_HOST:~/village_characters_cc0/cast/</code>';
    const errEl = document.getElementById('err');
    if (d.error) { errEl.style.display = 'block'; errEl.textContent = d.error; }
    else { errEl.style.display = 'none'; }
    document.getElementById('ps').innerHTML = '<b>Blender process:</b> ' + d.blender_ps;

    const sig = JSON.stringify(d.cards);
    if (sig !== lastSig) {
      lastSig = sig;
      const grid = document.getElementById('grid');
      grid.innerHTML = '';
      d.cards.forEach(c => grid.appendChild(makeCard(c)));
    }
  } catch (e) {}
}

poll();
setInterval(poll, 4000);
</script>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/api/status"):
            body = json.dumps(build_status()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/img/"):
            name = Path(self.path.split("?")[0].replace("/img/", "")).name
            p = LOCAL_DIR / name
            if p.exists():
                data = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Cache-Control", "max-age=60")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(404)
            self.end_headers()
            return
        body = PAGE_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    threading.Thread(target=poll_loop, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 8788), Handler)
    print("LIVE_MONITOR_NOFLICKER_READY http://127.0.0.1:8788", flush=True)
    srv.serve_forever()
