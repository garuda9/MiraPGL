# MiraPGL Simulation Server (`server/`)

Zero-dependency HTTP simulation server for **MiraPGL v1.0.0** with a built-in web UI and JSON API for developers & AI bots.

## Start the Server
```powershell
cd <repo-root>
python server/mirapgl_server.py --host 127.0.0.1 --port 8765
```
Open `http://127.0.0.1:8765` in your browser.

## Endpoints
- `GET  /api/version` — Per-mode version registry
- `GET  /api/live/status` — Active Live release & rollback count
- `GET  /api/transport/list` — Transport queue & archive
- `POST /api/check` — Static safety check (`{ "code": "..." }`)
- `POST /api/simulate` — Sandboxed execution (`{ "code": "...", "steps": 10000 }`)
- `POST /api/vm` — Run on `MiraPGLVM` (with clean interpreter fallback)
- `POST /api/transport/submit` — Test in Sandbox & queue SHA-256 bundle
- `POST /api/transport/promote` — Promote verified bundle to Live
- `POST /api/live/run` — Execute active Live program
