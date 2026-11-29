"""Interfaz web local del sistema Over/Under de yardas por pase.

    python app.py              -> http://localhost:8000
    python app.py --port 8080

Sin dependencias extra (servidor HTTP de la librería estándar).
"""
from __future__ import annotations

import argparse
import csv
import json
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import config as C
import run

WEB_DIR = C.BASE_DIR / "web"
LINEAS = C.BASE_DIR / "lineas_manual.csv"
_lock = threading.Lock()
_loaded: dict[int, tuple] = {}


def get_loaded(season: int, refresh: bool = False):
    with _lock:
        if refresh or season not in _loaded:
            _loaded[season] = run.load_all(season)
        return _loaded[season]


def semana(season: int, week: int | None):
    res, meta = run.compute(season, week, loaded=get_loaded(season))
    return {"meta": meta, "rows": json.loads(res.to_json(orient="records"))}


def add_line(body: dict):
    name = str(body.get("qb_name", "")).strip()
    line = float(body["line"])
    ov = int(body.get("over_odds") or -110)
    un = int(body.get("under_odds") or -110)
    casa = str(body.get("casa") or "manual").replace(",", " ")
    week = int(body["week"])
    if not name:
        raise ValueError("Falta el nombre del QB")
    with open(LINEAS, "a", newline="", encoding="utf-8") as f:
        csv.writer(f).writerow([week, name, line, ov, un, casa, "agregada desde la interfaz"])


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload, ctype="application/json; charset=utf-8"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self._send(200, (WEB_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/semana":
                season = int(q.get("season", 2026))
                week = int(q["week"]) if q.get("week") else None
                return self._send(200, semana(season, week))
            self._send(404, {"error": "no encontrado"})
        except Exception as e:
            traceback.print_exc()
            self._send(500, {"error": str(e)})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            if u.path == "/api/linea":
                add_line(body)
                return self._send(200, {"ok": True})
            if u.path == "/api/recargar":
                get_loaded(int(body.get("season", 2026)), refresh=True)
                return self._send(200, {"ok": True})
            self._send(404, {"error": "no encontrado"})
        except Exception as e:
            traceback.print_exc()
            self._send(400, {"error": str(e)})

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            print("  " + fmt % args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    args = ap.parse_args()
    print("Cargando datos y entrenando modelo (la primera vez tarda ~30 s) ...")
    get_loaded(2026)
    url = f"http://localhost:{args.port}"
    print(f"Listo -> {url}   (Ctrl+C para salir)")
    if not args.no_abrir:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
