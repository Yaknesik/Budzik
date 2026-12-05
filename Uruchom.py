"""Start: python Uruchom.py. Wszystkie zależności serwera pochodzą z Pythona."""
import argparse
import base64
import binascii
import hashlib
import hmac
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import webbrowser

from scripts import mechanika as rules
from scripts.pobudki import TestWakeUp

SERVICE_LOGIN = (
    bytes.fromhex("f599f3ac982137656c74663a7862267a"),
    bytes.fromhex("b5b3ceac4790029af96fb06cbc6fb5dc8f43d373cdbaf3d174764e847f250293"),
)
CHANNEL_LOGIN = (
    bytes.fromhex("7bfd150419fb9f04d300d00618cc4bdb"),
    bytes.fromhex("66e3dae18d835bc361e973d626b44f5b8d971498dd3d8f8ae0bccf6a4f1afe69"),
)


def matches_login(user, password, record):
    if not isinstance(user, str) or not isinstance(password, str):
        return False
    salt, expected = record
    credentials = json.dumps([user, password], separators=(",", ":")).encode("ascii")
    actual = hashlib.pbkdf2_hmac("sha256", credentials, salt, 600_000)
    return hmac.compare_digest(actual, expected)


ROOT = Path(__file__).resolve().parent
FILES = {"/symbols.ttf": ("html/symbols.ttf", "font/ttf"), "/docs.xor": ("html/docs.xor", "application/octet-stream"), "/2.gif": ("html/2.gif", "image/gif"), "/3.gif": ("html/3.gif", "image/gif"), "/4.mp3": ("html/4.mp3", "audio/mpeg"), "/5.mp3": ("html/5.mp3", "audio/mpeg"), "/6.mp3": ("html/6.mp3", "audio/mpeg"), "/": ("html/index.html", "text/html"), "/styl.css": ("html/styl.css", "text/css"),
         "/panel.js": ("scripts/panel.js", "text/javascript")}


class Handler(BaseHTTPRequestHandler):
    def send_data(self, code, body, content_type):
        self.send_response(code)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json_reply(self, code, result):
        self.send_data(code, json.dumps(result, ensure_ascii=False).encode(), "application/json")

    def local_request(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        return self.headers.get("Host") in hosts

    def send_video(self):
        path = ROOT / "html" / "1.mp4"
        if not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        start, end = 0, size - 1
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested)
            if match and any(match.groups()):
                first, last = match.groups()
                if first:
                    start = int(first)
                    end = min(int(last), end) if last else end
                else:
                    start = max(0, size - int(last))
            else:
                start = size
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if requested else 200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if requested:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with path.open("rb") as stream:
            stream.seek(start)
            remaining = end - start + 1
            try:
                while remaining:
                    chunk = stream.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def admin_authenticated(self):
        header = self.headers.get("Authorization", "")
        scheme, _, value = header.partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(value.encode(), self.server.admin_token.encode()):
            return True
        if scheme.lower() == "basic":
            try:
                pair = base64.b64decode(value, validate=True).decode("utf-8")
                user, separator, password = pair.partition(":")
                if separator and matches_login(user, password, SERVICE_LOGIN):
                    return True
            except (ValueError, binascii.Error):
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Budzik"')
        self.end_headers()
        return False

    def do_GET(self):
        if not self.local_request():
            return self.json_reply(403, {"error": "Wymagany adres lokalny."})
        if self.path.rstrip("/") == "/admin":
            self.send_data(200, (ROOT / "html/index.html").read_bytes(), "text/html")
            return
        if self.path == "/1.mp4":
            return self.send_video()
        if self.path == "/api/state":
            return self.api("state", {})
        if self.path in FILES:
            name, mime = FILES[self.path]
            return self.send_data(200, (ROOT / name).read_bytes(), mime)
        self.json_reply(404, {"error": "Brak takiej strony."})

    def do_POST(self):
        origin = self.headers.get("Origin")
        if not self.local_request() or (origin and origin != "http://" + self.headers["Host"]):
            return self.json_reply(403, {"error": "Wymagany adres lokalny."})
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError()
        except (ValueError, UnicodeDecodeError):
            return self.json_reply(400, {"error": "Niepoprawne dane formularza."})
        paths = {"/api/start": "start", "/api/verify": "verify", "/api/style": "style",
                 "/api/poll": "poll", "/api/alarm": "alarm"}
        if self.path == "/api/login":
            if matches_login(data.get("user"), data.get("password"), CHANNEL_LOGIN):
                return self.json_reply(200, {"mode":"channel"})
            if matches_login(data.get("user"), data.get("password"), SERVICE_LOGIN):
                self.json_reply(200, {"mode":"service", "token":self.server.admin_token})
            else:
                self.json_reply(403, {"error":"Niepoprawne dane."})
            return
        paths["/api/confirm"] = "confirm"
        if self.path == "/admin/test":
            if self.admin_authenticated():
                self.api("test", data)
            return
        if self.path not in paths:
            return self.json_reply(404, {"error": "Brak takiej operacji."})
        self.api(paths[self.path], data)

    def api(self, operation, data):
        try:
            with closing(sqlite3.connect(self.server.db_path)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN" if operation == "state" else "BEGIN IMMEDIATE")
                now = datetime.now()
                if operation == "start":
                    result = rules.RegistrationTicket.start(db, data).status()
                elif operation == "verify":
                    ticket = rules.RegistrationTicket(db, data.get("token"))
                    result = ticket.submit(data.get("step"), data.get("answer"))
                elif operation == "test":
                    TestWakeUp(db).trigger(now, data.get("sound", 4))
                    result = {"ok": True}
                elif operation == "poll":
                    pending = rules.confirmations(db, now)
                    result = {"ringing": rules.check_due(db, now), "pending": pending}
                elif operation == "confirm":
                    key = (data.get("id"), data.get("due"))
                    if not any((item["id"], item["due"]) == key for item in rules.confirmations(db, now)):
                        raise ValueError("Termin potwierdzenia minął.")
                    db.execute("INSERT OR REPLACE INTO consent VALUES (?, ?)", key)
                    result = {"ok": True}
                else:
                    if operation == "style":
                        rules.set_style(db, data)
                    if operation == "alarm":
                        rules.alarm_action(db, data, now)
                    result = rules.state(db, now)
            self.json_reply(200, result)
        except (ValueError, TypeError) as err:
            self.json_reply(400, {"error": str(err)})
        except sqlite3.Error:
            self.json_reply(503, {"error": "Pamięć chwilowo niedostępna. Spróbuj ponownie."})

    def log_message(self, fmt, *args):
        if args and str(args[1]) not in ("200", "304"):
            super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description="Budzik – lokalna aplikacja do ustawiania alarmów")
    parser.add_argument("--port", type=int, default=0, help="Port lokalny (0 = wolny port).")
    parser.add_argument("--bez-przegladarki", action="store_true", help="Tylko wypisz adres.")
    default_db = ROOT / "data" / "budzik.sqlite3"
    legacy_db = ROOT / "data" / "chronofon.sqlite3"
    if legacy_db.is_file() and not default_db.exists():
        default_db = legacy_db
    parser.add_argument("--baza", type=Path, default=default_db,
                        help="Lokalizacja pliku z ustawieniami.")
    args = parser.parse_args()
    args.baza.parent.mkdir(parents=True, exist_ok=True)
    rules.init_database(args.baza)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.db_path = args.baza
        server.admin_token = secrets.token_urlsafe(32)
        address = f"http://127.0.0.1:{server.server_port}"
        print(f"Budzik działa pod adresem {address}\nZatrzymanie: Ctrl+C", flush=True)
        if not args.bez_przegladarki:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, sqlite3.Error) as err:
        sys.exit(f"Nie udało się uruchomić budzika. Sprawdź dostęp do folderu i portu.\n{err}")
