#!/usr/bin/env python3
"""Notes & Rates API — курсова робота з «Мережних інформаційних технологій».

Нотатки (CRUD) + офіційні курси валют НБУ. Лише стандартна бібліотека Python.
Сервіс слухає 127.0.0.1:8000, назовні його відкриває Nginx через HTTPS
на api.serhii-menok.politechlinux.webuniverseua.com.
"""
import json
import os
import re
import subprocess
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import auth
import nbu
from storage import NoteStore

APP_VERSION = "1.0.0"                     # статична версія, міняємо вручну при релізі
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HOST = os.environ.get("API_HOST", "127.0.0.1")
PORT = int(os.environ.get("API_PORT", "8000"))
NOTES_FILE = os.environ.get("NOTES_FILE", os.path.join(BASE_DIR, "notes.json"))
# Звідки браузеру дозволено звертатися до API (CORS). Кілька — через кому.
ALLOWED_ORIGINS = os.environ.get(
    "ALLOWED_ORIGINS",
    "https://serhii-menok.politechlinux.webuniverseua.com",
).split(",")
MAX_BODY = 64 * 1024
STARTED_AT = time.time()

store = NoteStore(NOTES_FILE)


def detect_git_commit():
    """Git-версія визначається автоматично при старті сервісу:
    виконуємо `git rev-parse --short HEAD` у папці проєкту.
    Тому на сервері код розгортається через `git clone` / `git pull`, а не scp."""
    try:
        r = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=BASE_DIR,
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return os.environ.get("GIT_COMMIT", "unknown")


GIT_COMMIT = detect_git_commit()


# ===================== маршрутизація =====================

class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class Request:
    def __init__(self, params, query, body, key_name):
        self.params = params        # з шляху: /notes/{id} -> {"id": "5"}
        self.query = query          # з рядка запиту: ?q=abc -> {"q": "abc"}
        self.body = body            # розібраний JSON тіла
        self.key_name = key_name    # ім'я ключа, яким автентифіковано запит


ROUTES = []


def route(method, path, description, public=False):
    """Декоратор: реєструє ендпоінт. З цього ж списку будується карта ендпоінтів GET /.
    public=True — службовий ендпоінт, працює без ключа."""
    pattern = re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path) + "$")

    def decorator(fn):
        ROUTES.append({"method": method, "path": path, "pattern": pattern,
                       "handler": fn, "public": public, "description": description})
        return fn
    return decorator


# ---------- допоміжні перевірки ----------

def note_id(req):
    try:
        return int(req.params["id"])
    except ValueError:
        raise ApiError(400, "id має бути цілим числом")


def require_note(req):
    note = store.get(note_id(req))
    if note is None:
        raise ApiError(404, "Нотатку не знайдено")
    return note


def body_text(req, required):
    body = req.body or {}
    text = body.get("text")
    if text is None and not required:
        return None
    if not isinstance(text, str) or not text.strip():
        raise ApiError(400, 'Поле "text" обов\'язкове і має бути непорожнім рядком')
    if len(text) > 2000:
        raise ApiError(400, "Нотатка задовга (максимум 2000 символів)")
    return text.strip()


def body_tag(req):
    tag = (req.body or {}).get("tag")
    if tag is None:
        return None
    if not isinstance(tag, str) or len(tag) > 50:
        raise ApiError(400, 'Поле "tag" має бути рядком до 50 символів')
    return tag.strip()


def rates_or_503():
    try:
        return nbu.get_rates()
    except nbu.SourceUnavailable as e:
        raise ApiError(503, f"Сервіс курсів НБУ недоступний: {e}")


def find_rate(rates, code):
    code = code.upper()
    if code == "UAH":
        return {"code": "UAH", "name": "Українська гривня", "rate": 1.0, "date": None}
    if code not in rates:
        raise ApiError(404, f"Валюту {code} не знайдено в курсах НБУ")
    return rates[code]


# ===================== службові ендпоінти (без ключа) =====================

@route("GET", "/", "Карта ендпоінтів: перелік усіх ендпоінтів з описом", public=True)
def endpoint_map(req):
    return 200, {
        "service": "Notes & Rates API",
        "auth": "Заголовок X-API-Key обов'язковий для всіх ендпоінтів, крім public",
        "endpoints": [
            {"method": r["method"], "path": r["path"],
             "public": r["public"], "description": r["description"]}
            for r in ROUTES
        ],
    }


@route("GET", "/version", "Версія застосунку і git-хеш коміту", public=True)
def version(req):
    return 200, {"version": APP_VERSION, "git_commit": GIT_COMMIT}


@route("GET", "/health", "Чи працює сервіс", public=True)
def health(req):
    ok = store.is_readable()
    return (200 if ok else 503), {
        "status": "ok" if ok else "degraded",
        "uptime_seconds": int(time.time() - STARTED_AT),
        "storage": "ok" if ok else "error",
        "nbu": nbu.status(),
    }


# ===================== основні ендпоінти (з ключем) =====================

@route("GET", "/me", "Ім'я, група і ключ, яким зроблено запит")
def me(req):
    return 200, {"name": "Сергій Меньок", "group": "КІСК-12", "api_key_name": req.key_name}


@route("GET", "/notes", "Список нотаток; фільтри ?q=текст і ?tag=тег")
def list_notes(req):
    notes = store.list(q=req.query.get("q"), tag=req.query.get("tag"))
    return 200, {"count": len(notes), "notes": notes}


@route("POST", "/notes", 'Створити нотатку, тіло {"text": "...", "tag": "..."}')
def create_note(req):
    note = store.create(body_text(req, required=True), body_tag(req) or "")
    return 201, note


@route("GET", "/notes/stats", "Статистика: скільки нотаток, закріплених, по тегах")
def notes_stats(req):
    return 200, store.stats()


@route("POST", "/notes/from-rate", 'Зберегти поточний курс як нотатку, тіло {"code": "USD"}')
def note_from_rate(req):
    code = (req.body or {}).get("code")
    if not isinstance(code, str) or not code:
        raise ApiError(400, 'Поле "code" обов\'язкове, наприклад "USD"')
    rates, meta = rates_or_503()
    r = find_rate(rates, code)
    text = f"Курс НБУ {r['code']} ({r['name']}) на {r['date']}: {r['rate']} грн"
    if meta["stale"]:
        text += " (дані з кешу, НБУ був недоступний)"
    return 201, store.create(text, "курси")


@route("GET", "/notes/{id}", "Одна нотатка за id")
def get_note(req):
    return 200, require_note(req)


@route("PUT", "/notes/{id}", 'Змінити нотатку, тіло {"text": "...", "tag": "..."}')
def update_note(req):
    require_note(req)
    text, tag = body_text(req, required=False), body_tag(req)
    if text is None and tag is None:
        raise ApiError(400, 'Потрібне хоча б одне поле: "text" або "tag"')
    return 200, store.update(note_id(req), text=text, tag=tag)


@route("DELETE", "/notes/{id}", "Видалити нотатку")
def delete_note(req):
    if not store.delete(note_id(req)):
        raise ApiError(404, "Нотатку не знайдено")
    return 200, {"deleted": note_id(req)}


@route("POST", "/notes/{id}/pin", "Закріпити нотатку (показується першою)")
def pin_note(req):
    require_note(req)
    return 200, store.update(note_id(req), pinned=True)


@route("DELETE", "/notes/{id}/pin", "Відкріпити нотатку")
def unpin_note(req):
    require_note(req)
    return 200, store.update(note_id(req), pinned=False)


@route("GET", "/rates", "Усі курси валют НБУ на сьогодні; фільтр ?q=долар")
def list_rates(req):
    rates, meta = rates_or_503()
    items = sorted(rates.values(), key=lambda r: r["code"])
    q = req.query.get("q")
    if q:
        q = q.lower()
        items = [r for r in items if q in r["code"].lower() or q in r["name"].lower()]
    return 200, {"meta": meta, "count": len(items), "rates": items}


@route("GET", "/rates/{code}", "Курс однієї валюти, наприклад /rates/USD")
def get_rate(req):
    rates, meta = rates_or_503()
    return 200, {"meta": meta, **find_rate(rates, req.params["code"])}


@route("GET", "/convert", "Конвертація: ?from=USD&to=EUR&amount=100 (UAH теж можна)")
def convert(req):
    src = req.query.get("from", "").upper()
    dst = req.query.get("to", "UAH").upper()
    if not src:
        raise ApiError(400, "Параметр from обов'язковий")
    try:
        amount = float(req.query.get("amount", "1"))
    except ValueError:
        raise ApiError(400, "amount має бути числом")
    if amount <= 0:
        raise ApiError(400, "amount має бути більшим за 0")
    rates, meta = rates_or_503()
    r_from, r_to = find_rate(rates, src), find_rate(rates, dst)
    # через гривню: amount * (грн за 1 src) / (грн за 1 dst)
    result = amount * r_from["rate"] / r_to["rate"]
    return 200, {"meta": meta, "from": src, "to": dst, "amount": amount,
                 "result": round(result, 4)}


# ===================== HTTP-обробник =====================

class Handler(BaseHTTPRequestHandler):
    server_version = "NotesAPI/" + APP_VERSION

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def do_OPTIONS(self):
        # Preflight-запит браузера перед POST/PUT/DELETE або запитом із X-API-Key.
        # Браузер не додає в нього наш ключ, тому OPTIONS ключа не потребує.
        self.send_response(204)
        self.send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---------- основна логіка ----------
    def dispatch(self, method):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(url.query).items()}

        path_exists = False
        for r in ROUTES:
            m = r["pattern"].match(path)
            if not m:
                continue
            path_exists = True
            if r["method"] != method:
                continue
            try:
                key_name = None
                if not r["public"]:
                    key_name = auth.check(self.headers.get("X-API-Key"))
                    if key_name is None:
                        raise ApiError(401, "Відсутній або неправильний ключ API (заголовок X-API-Key)")
                body = self.read_json() if method in ("POST", "PUT") else None
                status, data = r["handler"](Request(m.groupdict(), query, body, key_name))
            except ApiError as e:
                status, data = e.status, {"error": e.message}
            except Exception:
                traceback.print_exc()
                status, data = 500, {"error": "Внутрішня помилка сервера"}
            return self.send_json(status, data)

        if path_exists:
            self.send_json(405, {"error": f"Метод {method} не підтримується для {path}"})
        else:
            self.send_json(404, {"error": "Ендпоінт не знайдено. Перелік: GET /"})

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return None
        if length > MAX_BODY:
            raise ApiError(413, "Тіло запиту завелике")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ApiError(400, "Тіло запиту має бути коректним JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "Тіло запиту має бути JSON-об'єктом")
        return data

    def send_cors_headers(self):
        origin = self.headers.get("Origin")
        if origin in ALLOWED_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_cors_headers()
        self.end_headers()
        self.wfile.write(body)


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Notes & Rates API {APP_VERSION} ({GIT_COMMIT}) на http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
