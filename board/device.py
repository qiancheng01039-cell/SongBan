"""局域网通信与设备状态。板端数据库仅保存结构化事件、身份和配对摘要。"""
import copy
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import ssl
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from uuid import uuid4

from focus import Focus
from vision import read_key, save_key

TTL = 48 * 3600
ALERTS = {"remind", "deadline", "book_closed"}


def digest(data):
    return hashlib.sha256(data.encode()).hexdigest()


class Device:
    def __init__(self, folder, simulated=False):
        self.simulated = simulated
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(folder / "events.sqlite"), check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, data TEXT);
            CREATE TABLE IF NOT EXISTS meta(name TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS commands(id TEXT PRIMARY KEY, ts INTEGER);
            CREATE TABLE IF NOT EXISTS voice_actions(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT UNIQUE, ts INTEGER, data TEXT
            );
        """)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO meta VALUES('device',?)", (uuid4().hex,))
            self.db.execute("INSERT OR IGNORE INTO meta VALUES('auth','')")
        self.device = self.meta("device")
        self.linked_key_path = folder / "paired-map.key"
        self.map_key = ""
        self.key_source = "missing"
        if not simulated:
            self.map_key = os.getenv("MODELBEST_API_KEY", "").strip() or read_key(folder / "map.key")
            if self.map_key:
                self.key_source = "local"
            elif self.meta("auth"):
                self.map_key = read_key(self.linked_key_path)
                if self.map_key:
                    self.key_source = "paired"
        self.focus = Focus(self.emit, 12, 10) if simulated else Focus(self.emit)
        self.vision = "simulation" if simulated else "idle"
        self.vision_error = ""
        self.camera_offline = False
        self.voice = "idle"
        self.voice_model = ""
        self.wake = "off"
        self.sound = threading.Event()
        self.next_cleanup = 0
        self.code = ""
        self.code_until = 0
        self.failures = 0
        self.last_online = 0
        self.cleanup()
        if not self.meta("auth"):
            self.issue_code()

    def meta(self, key):
        return self.db.execute("SELECT value FROM meta WHERE name=?", (key,)).fetchone()[0]

    def emit(self, event):
        self.db.execute("INSERT INTO events(ts,data) VALUES(?,?)",
                        (int(time.time() * 1000), json.dumps(event, ensure_ascii=False)))
        if event["kind"] in ALERTS:
            self.sound.set()

    @contextmanager
    def change(self):
        with self.lock:
            previous = copy.copy(self.focus)
            try:
                with self.db:
                    yield self.focus
            except Exception:
                self.focus = previous
                raise

    def cleanup(self):
        with self.lock, self.db:
            cutoff = int((time.time() - TTL) * 1000)
            for table in ("events", "commands", "voice_actions"):
                self.db.execute("DELETE FROM " + table + " WHERE ts < ?", (cutoff,))
            self.next_cleanup = time.monotonic() + 60

    def tick(self):
        now = time.monotonic()
        if now >= self.next_cleanup:
            self.cleanup()
        with self.change() as focus:
            focus.tick(now)
            if now >= self.code_until:
                self.code = ""

    def issue_code(self):
        with self.lock:
            self.code = "%06d" % secrets.randbelow(1000000)
            self.code_until = time.monotonic() + 180
            self.failures = 0

    def pair(self, code):
        with self.lock, self.db:
            if not self.code or time.monotonic() >= self.code_until or self.failures >= 5:
                raise PermissionError()
            if not re.fullmatch(r"[0-9]{6}", code) or not hmac.compare_digest(code, self.code):
                self.failures += 1
                if self.failures >= 5:
                    self.code = ""
                raise PermissionError()
            token = secrets.token_hex(32)
            self.clear_linked_key()
            self.db.execute("UPDATE meta SET value=? WHERE name='auth'", (digest(token),))
            self.code = ""
            return dict(token=token, device=self.device, simulated=self.simulated)

    def clear_linked_key(self):
        self.linked_key_path.unlink(missing_ok=True)
        if self.key_source == "paired":
            if self.focus.mode == "running":
                self.control("pause")
            self.map_key = ""
            self.key_source = "missing"
            self.voice = "idle"

    def configure_key(self, body):
        if self.simulated or self.key_source == "local" or self.focus.mode != "idle":
            raise ValueError("请在设备空闲时配置")
        if body.get("device") != self.device:
            raise ValueError("设备已更换")
        if body.get("op") == "clear":
            self.clear_linked_key()
        elif body.get("op") == "save":
            key = body["key"]
            save_key(self.linked_key_path, key)
            self.map_key = key
            self.key_source = "paired"
            self.voice = "idle"
            self.code = ""
        else:
            raise ValueError("无效操作")
        return dict(device=self.device, mapKey=self.key_source)

    def control(self, op, task="", request_id=None, session=None):
        with self.change() as focus:
            if request_id is not None:
                if not re.fullmatch("[a-f0-9-]{36}", request_id):
                    raise ValueError()
                row = self.db.execute("INSERT OR IGNORE INTO commands VALUES(?,?)",
                                      (request_id, int(time.time() * 1000)))
                if not row.rowcount:
                    return
                if session != focus.session:
                    raise ValueError("stale session")
            if op in ("start", "resume") and not self.simulated and not self.map_key:
                raise ValueError("请先在电脑端配置 MAP 密钥")
            focus.command(op, time.monotonic(), task)
            if not self.simulated and op in ("start", "resume", "pause", "end", "complete"):
                self.vision = "waiting" if focus.mode == "running" else "idle"
                self.vision_error = ""
        if os.getenv("MAIXVISION") == "1":
            print(f"[松伴] 专注操作 {op}，状态 {focus.mode}", flush=True)

    def save_voice_actions(self, generation, call_id, actions):
        with self.lock, self.db:
            if self.focus.mode != "running" or self.focus.generation != generation:
                raise ValueError("对话已结束")
            prefix = call_id + "/"
            stored = self.db.execute("SELECT data FROM voice_actions WHERE instr(call_id,?)=1 ORDER BY seq",
                                     (prefix,)).fetchall()
            if stored:
                if [json.loads(row[0]) for row in stored] != actions:
                    raise ValueError("重复的调用编号与原内容不符")
                return
            timestamp = int(time.time() * 1000)
            self.db.executemany("INSERT INTO voice_actions(call_id,ts,data) VALUES(?,?,?)",
                                [(prefix + str(i), timestamp, json.dumps(action, ensure_ascii=False))
                                 for i, action in enumerate(actions)])

    def status(self):
        with self.lock:
            return dict(self.focus.status(time.monotonic()), voice=self.voice, voiceModel=self.voice_model,
                        wake=self.wake if self.focus.mode == "running" else "off",
                        mapKey=self.key_source, vision="offline" if self.camera_offline else self.vision,
                        visionError="相机暂时无画面" if self.camera_offline else self.vision_error)

    def request(self, path, token, body):
        with self.lock:
            if path == "/v1/pair":
                return self.pair(body["code"])
            if not hmac.compare_digest(self.meta("auth"), digest(token)):
                raise PermissionError()
            self.last_online = time.monotonic()
            if path == "/v1/map-key":
                return self.configure_key(body)
            if path == "/v1/forget":
                self.clear_linked_key()
                with self.db:
                    self.db.execute("UPDATE meta SET value='' WHERE name='auth'")
                self.issue_code()
                return {"ok": True}
            if path != "/v1/sync":
                raise ValueError()
            after = body["after"]
            if type(after) is not int or not 0 <= after < 2**53:
                raise ValueError()
            voice_after = body.get("voiceAfter", 0)
            if type(voice_after) is not int or not 0 <= voice_after < 2**53:
                raise ValueError()
            if "op" in body:
                task = body.get("task", "")
                if not isinstance(task, str) or len(task) > 48:
                    raise ValueError()
                self.control(body["op"], task, body["id"], body["session"])
            rows = self.db.execute("SELECT seq,ts,data FROM events WHERE seq>? ORDER BY seq LIMIT 101", (after,))
            events = [dict(json.loads(data), seq=seq, ts=ts) for seq, ts, data in rows]
            high = self.db.execute("SELECT seq FROM sqlite_sequence WHERE name='events'").fetchone()
            actions = []
            if "voiceAfter" in body:
                rows = self.db.execute("SELECT seq,ts,data FROM voice_actions WHERE seq>? ORDER BY seq LIMIT 26",
                                       (voice_after,))
                now = int(time.time() * 1000)
                actions = [dict(json.loads(data), seq=seq, ageMs=max(0, now-ts)) for seq, ts, data in rows]
            return dict(device=self.device, state=self.status(), simulated=self.simulated,
                        high=high[0] if high else 0, events=events[:100], voiceActions=actions[:25],
                        more=len(events) > 100 or len(actions) > 25)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            reply = self.server.device.request(self.path, token, data)
            code = 200
        except PermissionError:
            code, reply = 403, {}
        except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
            code, reply = 409, {}
        except (sqlite3.Error, OSError):
            code, reply = 503, {}
        raw = json.dumps(reply).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class LocalServer(ThreadingHTTPServer):
    def server_bind(self):
        # 配对只用 IP。HTTPServer 默认的 getfqdn 在热点断网时会阻塞启动数十秒。
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(4)
        return self.context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), address

    def handle_error(self, request, client_address):
        # 中途断开与证书指纹不匹配时客户端都会关闭连接。
        pass


def serve(folder: Path, device, port=8765):
    cert, key = folder / "cert.pem", folder / "key.pem"
    if not (cert.exists() and key.exists()):
        config = Path(sys.prefix) / "Library/ssl/openssl.cnf"
        options = ["-config", str(config)] if config.exists() else []
        subprocess.run(["openssl", "req", *options, "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-subj", "/CN=SongBan", "-days", "3650", "-keyout", str(key),
                        "-out", str(cert)], check=True, stderr=subprocess.PIPE)
        key.chmod(0o600)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert), str(key))
    der = ssl.PEM_cert_to_DER_cert(cert.read_text())
    server = LocalServer(("127.0.0.1" if device.simulated else "0.0.0.0", port), Handler)
    server.context, server.device = context, device
    server.pin = hashlib.sha256(der).hexdigest().upper()[:16]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
