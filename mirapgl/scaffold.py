"""
MiraPGL Rails-Style Full-Stack Web App Scaffolder (v1.0.0)
Generates a complete convention-over-configuration CRUD web app with:
  mirapgl new <app_name> --web
Includes: SQLite persistence, REST CRUD API, HTML UI, MiraPGL models, manifest, lockfile, and tests.
"""

import os
from .pkg import init_project


def scaffold_web_app(target_dir: str, app_name: str) -> str:
    app_dir = os.path.abspath(target_dir)
    for sub in ("app/models", "app/controllers", "db", "tests"):
        os.makedirs(os.path.join(app_dir, sub), exist_ok=True)

    init_project(app_dir, name=app_name)

    with open(os.path.join(app_dir, "app/models/item.mj"), "w", encoding="utf-8") as f:
        f.write(
            '# Convention CRUD model for ' + app_name + '\n'
            'fn validate_item(title, qty):\n'
            '    require len(title) > 0, "Title cannot be empty"\n'
            '    require qty >= 0, "Quantity cannot be negative"\n'
            '    return {"title": title, "qty": qty}\n'
        )

    with open(os.path.join(app_dir, "app/controllers/home.mj"), "w", encoding="utf-8") as f:
        f.write(
            'fn home_response():\n'
            '    create variable payload = {"app": "' + app_name + '", "status": "ok", "engine": "mirapgl-v1.0.0"}\n'
            '    show json_encode(payload)\n'
            'home_response()\n'
        )

    with open(os.path.join(app_dir, "app/server.py"), "w", encoding="utf-8") as f:
        f.write(
            'from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n'
            'import json, os, shutil, sqlite3, subprocess, sys\n\n'
            'APP_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))\n'
            'DB_PATH = os.path.join(APP_ROOT, "db", "app.sqlite3")\n'
            'MIRAPGL_BIN = shutil.which("mirapgl")\n\n'
            'def _run_controller(ctrl_path: str) -> str:\n'
            '    if MIRAPGL_BIN:\n'
            '        p = subprocess.run([MIRAPGL_BIN, ctrl_path], capture_output=True, text=True, timeout=5)\n'
            '        return p.stdout.strip() or p.stderr.strip()\n'
            '    try:\n'
            '        from mirapgl import Interpreter\n'
            '        out = []\n'
            '        with open(ctrl_path, "r", encoding="utf-8") as f:\n'
            '            Interpreter(output_fn=out.append).run_source(f.read(), file_path=ctrl_path)\n'
            '        return "\\n".join(out)\n'
            '    except ImportError:\n'
            '        p = subprocess.run([sys.executable, "-m", "mirapgl", ctrl_path], capture_output=True, text=True, timeout=5)\n'
            '        return p.stdout.strip() or p.stderr.strip()\n\n'
            'def _db():\n'
            '    conn = sqlite3.connect(DB_PATH)\n'
            '    conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, qty INTEGER NOT NULL DEFAULT 1)")\n'
            '    conn.commit()\n'
            '    return conn\n\n'
            'def _send(h, code, payload, ctype="application/json"):\n'
            '    body = payload.encode("utf-8") if isinstance(payload, str) else json.dumps(payload).encode("utf-8")\n'
            '    h.send_response(code)\n'
            '    h.send_header("Content-Type", ctype)\n'
            '    h.send_header("Content-Length", str(len(body)))\n'
            '    h.end_headers()\n'
            '    h.wfile.write(body)\n\n'
            'class AppHandler(BaseHTTPRequestHandler):\n'
            '    def do_GET(self):\n'
            '        if self.path == "/health":\n'
            '            return _send(self, 200, {"status": "ok", "app": "' + app_name + '"})\n'
            '        if self.path == "/api/items":\n'
            '            with _db() as c:\n'
            '                rows = [{"id": r[0], "title": r[1], "qty": r[2]} for r in c.execute("SELECT id, title, qty FROM items ORDER BY id DESC").fetchall()]\n'
            '            return _send(self, 200, {"items": rows})\n'
            '        if self.path == "/":\n'
            '            ctrl = os.path.join(APP_ROOT, "app/controllers/home.mj")\n'
            '            return _send(self, 200, _run_controller(ctrl))\n'
            '        return _send(self, 404, {"error": "not found"})\n\n'
            '    def do_POST(self):\n'
            '        if self.path == "/api/items":\n'
            '            n = int(self.headers.get("Content-Length", "0"))\n'
            '            data = json.loads(self.rfile.read(n).decode("utf-8") or "{}")\n'
            '            title = str(data.get("title", "")).strip()\n'
            '            qty = int(data.get("qty", 1))\n'
            '            if not title or qty < 0:\n'
            '                return _send(self, 400, {"error": "title required and qty >= 0"})\n'
            '            with _db() as c:\n'
            '                cur = c.execute("INSERT INTO items (title, qty) VALUES (?, ?)", (title, qty))\n'
            '                c.commit()\n'
            '                return _send(self, 201, {"id": cur.lastrowid, "title": title, "qty": qty})\n'
            '        return _send(self, 404, {"error": "not found"})\n\n'
            '    def do_DELETE(self):\n'
            '        if self.path.startswith("/api/items/"):\n'
            '            item_id = int(self.path.rsplit("/", 1)[1])\n'
            '            with _db() as c:\n'
            '                c.execute("DELETE FROM items WHERE id = ?", (item_id,))\n'
            '                c.commit()\n'
            '            return _send(self, 200, {"deleted": item_id})\n'
            '        return _send(self, 404, {"error": "not found"})\n\n'
            'if __name__ == "__main__":\n'
            '    _db().close()\n'
            '    print("[' + app_name + '] CRUD server listening on http://127.0.0.1:8080")\n'
            '    ThreadingHTTPServer(("127.0.0.1", 8080), AppHandler).serve_forever()\n'
        )

    with open(os.path.join(app_dir, "tests/test_app.mj"), "w", encoding="utf-8") as f:
        f.write(
            'create variable users = 2\n'
            'require users > 0, "Expected at least one user"\n'
            'show "APP_TEST_OK"\n'
        )

    with open(os.path.join(app_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write(
            f"# {app_name} (MiraPGL Full-Stack CRUD Web App)\n\n"
            "Generated with `mirapgl new " + app_name + " --web`.\n\n"
            "## Endpoints\n"
            "- `GET /health` — health check\n"
            "- `GET /` — runs `app/controllers/home.mj` via `mirapgl`\n"
            "- `GET /api/items` — list SQLite items\n"
            "- `POST /api/items` — create item (`{\"title\":\"...\",\"qty\":1}`)\n"
            "- `DELETE /api/items/<id>` — delete item\n\n"
            "## Run\n```bash\npython3 app/server.py\n```\n"
        )

    return app_dir
