"""Temporary, single-phone LAN controller. No Weixin credentials are handled here."""
import base64
import ipaddress
import json
import secrets
import socket
import threading
import time
import http.client
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from nacl.exceptions import CryptoError
from nacl.secret import SecretBox
import segno

import wechat_agent as agent
from wechat_instant import Tickets

NETWORKS = tuple(map(ipaddress.ip_network, ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]))
LAN_PORT = 47826


def addresses():
    try:
        ips = socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        return []
    return list(dict.fromkeys(ip for ip in ips if any(ipaddress.ip_address(ip) in net for net in NETWORKS)))


def phone_route(remote):
    try:
        phone = ipaddress.IPv4Address(remote)
    except ValueError:
        raise ValueError("请填写手机 Wi-Fi 设置中的 IPv4 地址。") from None
    local = addresses()
    if str(phone) in local or not any(phone in net for net in NETWORKS):
        raise ValueError("请填写手机自己的局域网 IPv4 地址。")
    # Let Windows select the route, including routed Wi-Fi and multiple adapters.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((str(phone), LAN_PORT))
        source = probe.getsockname()[0]
    if source not in local:
        raise ValueError("当前没有可用于这台手机的局域网地址，请检查网络和 VPN。")
    return source


def stamp(ts):
    return datetime.fromtimestamp(ts, agent.CHINA).strftime("%Y-%m-%d %H:%M")


def job_view(row, *, phone=False):
    view = dict(row, target=agent.chat_name(row), due=stamp(row["due"]),
                version=agent.job_version(row), canSend=agent.can_send_now(row),
                editable=row["status"] in ("pending","failed","canceled"))
    if phone and not view["canSend"]:
        view["message"] = ""
    return view


def change_record(action, data, ensure_worker=None):
    changes = None
    if action == "edit":
        changes, _ = fields(data)
        changes.update(title_key=data.get("titleKey",""),unbind=data.get("unbind") is True,
                       firstDue=data.get("firstDue"))
    elif action != "delete":
        raise ValueError("未知记录操作。")
    if data.get("confirmed") is not True:
        raise ValueError("请确认本次修改。")
    return agent.change_job(data.get("id"),data.get("version"),changes,ensure_worker)


def fields(data, *, channel_db=None):
    def field(name, limit):
        value = data.get(name, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError("输入内容过长或格式有误。")
        return value.strip()
    target, message = field("target", 120), field("message", 1000)
    if not agent.valid_target(target) or not agent.valid_target(message):
        raise ValueError("请填写完整会话名和单行正文。")
    rotation = field("members", 2000).splitlines() if data.get("rotate") else None
    if rotation is not None and len(rotation) > 50:
        raise ValueError("每组轮换最多 50 位。")
    repeat = "once" if rotation is not None else field("repeat", 12)
    if repeat not in (*agent.REPEAT, "monthly", "cron"):
        raise ValueError("请选择重复规则。")
    when, cron = field("time", 20), field("cron", 100)
    member = "" if rotation is not None else agent.normalize_mention(field("mention", 100))
    due, interval, expression = agent.schedule_start(when, repeat, cron)
    if expression and type(data.get("id")) is int:
        if channel_db is not None:
            row = channel_db.execute("SELECT * FROM jobs WHERE id=?", (data["id"],)).fetchone()
        else:
            with closing(agent.database()) as conn:
                row = conn.execute("SELECT * FROM jobs WHERE id=?", (data["id"],)).fetchone()
            if not row or data.get("version") != agent.job_version(row):
                raise ValueError("任务已变化，请刷新后重试。")
            due = agent.edit_due(row, due, expression)
    preview = [(due, member)]
    if rotation is not None:
        preview = agent.weekly_slots(due, rotation)
    elif interval or expression:
        for _ in range(2):
            due = agent.next_due(due, interval, expression, due)
            preview.append((due, member))
    return dict(target=target, message=message, time=when, repeat=repeat, cron=cron,
                mention=member, rotation=rotation, cycle=bool(rotation and data.get("cycle"))), [
        stamp(ts) + ("  @" + who if who else "") for ts, who in preview]


def encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


class Controller:
    def __init__(self, ip, create, launch, port=0, *, replies=None, ensure_worker=None):
        self.ensure_worker = ensure_worker
        self._tickets = Tickets()
        self.replies = replies
        if ip not in addresses() and ip != "127.0.0.1":
            raise ValueError("请选择本机的局域网地址。")
        self.create, self.launch = create, launch
        self.box = SecretBox(secrets.token_bytes(32))
        self.peer = None
        self.expiry = time.monotonic() + 300
        self.stage = 0
        self.lock = threading.Lock()
        self.used = set()
        self.created = {}
        self.immediate = {}
        self.closed = False
        self.files = {"/": (agent.RESOURCES / "mobile.html").read_bytes().replace(
                          b"/*JOBS*/",(agent.RESOURCES / "job_ui.css").read_bytes()).replace(
                          b"/*REPLY*/",(agent.RESOURCES / "reply.css").read_bytes()),
                      "/app.js": b"\n".join((agent.RESOURCES / js).read_bytes() for js in ("job_ui.js","reply.js","mobile.js")),
                      "/nacl.js": (agent.RESOURCES / "vendor/nacl-fast.min.js").read_bytes()}
        if not port and ip != "127.0.0.1":
            port = LAN_PORT
        try:
            self.server = PairingServer((ip, port), Handler)
        except OSError as error:
            raise ValueError(f"无法监听 {ip}:{port}。请断开其他助手的配对并检查所选网卡。") from error
        self.server.controller = self
        self.host = f"{ip}:{self.server.server_port}"
        self.url = "http://" + self.host + "/"
        self.link = self.url + "#" + encode(bytes(self.box))
        self.qr = segno.make_qr(self.link, error="m")
        threading.Thread(target=self.server.serve_forever, args=(.12,), daemon=True).start()
        self.local_ok = self.check_local()

    def check_local(self):
        # Bypass system proxies. A self-check must never claim that a phone reached us.
        client = http.client.HTTPConnection(self.host, timeout=2)
        try:
            client.request("GET", "/")
            response = client.getresponse()
            return response.status == 200 and response.read() == self.files["/"]
        except (OSError, http.client.HTTPException):
            return False
        finally:
            client.close()

    def close(self):
        if not self.closed:
            self.closed = True
            self.server.shutdown()
            self.server.server_close()

    def transact(self, raw, ip):
        with self.lock:
            if self.closed or time.monotonic() >= self.expiry or self.peer not in (None, ip):
                raise PermissionError
            box = self.box
            decrypted = box.decrypt(raw)
            nonce = raw[:24]
            if nonce in self.used or len(self.used) >= 10000:
                raise PermissionError
            data = json.loads(decrypted)
            if not isinstance(data, dict) or data.get("direction") != "phone":
                raise PermissionError
            self.used.add(nonce)
            if self.peer is None:
                if data.get("action") != "pair":
                    raise PermissionError
                self.box = SecretBox(secrets.token_bytes(32))
                self.peer = ip
                self.link = self.qr = None
                self.expiry = time.monotonic() + 7200
                out = {"session": encode(bytes(self.box))}
            else:
                try:
                    out = self.dispatch(data)
                except (ValueError, RuntimeError) as exc:
                    out = {"error": str(exc)[:240]}
                except Exception:
                    out = {"error": "电脑端操作未完成。请先刷新记录确认结果。"}
            out["reply"] = encode(nonce)
            return bytes(box.encrypt(json.dumps(out, ensure_ascii=False).encode()))

    def dispatch(self, data):
        action = data.get("action")
        if action == "replies" and self.replies:
            return self.replies(data)
        if action == "login":
            return {"info": self.launch()}
        if action == "status":
            code, info = agent.desktop({"mode": "probe"})
            return {"ready": code == 0, "info": info, "background": agent.background_enabled()}
        if action == "prepare":
            return agent.prepare_from_ui(data,self._tickets)
        if action == "lookup":
            controls=data.get("allowControls") is True and agent.background_enabled()
            return agent.current_chat(data.get("target",""),lookup=True,allow_controls=controls,discover=controls)
        if action == "check":
            name = data.get("target")
            if not isinstance(name, str) or len(name) > 120:
                raise ValueError("请输入完整昵称、备注或群聊全名。")
            code, info = agent.check_chat(name.strip(), bool(data.get("group")),
                                          **({"title_key":data["titleKey"]} if data.get("titleKey") else {}))
            return {"error" if code else "info": info}
        if action == "preview":
            config, preview = fields(data)
            return {"preview": preview}
        if action == "now":
            key = data.get("idempotency")
            if not isinstance(key, str) or len(key) != 22 or self.closed:
                raise ValueError("请重新确认发送。")
            if key not in self.immediate:
                auth = {"instant":self._tickets, "ticket":data["trayTicket"]} if "trayTicket" in data else {}
                if "id" in data:
                    if type(data["id"]) is not int:
                        raise ValueError("请刷新任务记录。")
                    result = agent.send_now(job_id=data["id"],original=data.get("original"),version=data.get("version") or "",
                                              target=data.get("target",""),title_key=data.get("titleKey",""),**auth)
                else:
                    if data.get("rotate"):
                        raise ValueError("轮换任务请使用定时计划。")
                    config, _ = fields(dict(data, time="now", repeat="once"))
                    result = agent.send_now(target=config["target"], message=config["message"],
                                              mention=config["mention"], title_key=data.get("titleKey",""),**auth)
                self.immediate[key] = result
            return dict(self.immediate[key])
        if action == "add":
            key = data.get("idempotency")
            if not isinstance(key, str) or len(key) != 22:
                raise ValueError("请重新预览任务。")
            if key not in self.created:
                config, _ = fields(data)
                if data.get("titleKey"):
                    config["title_key"]=data["titleKey"]
                target, message = config.pop("target"), config.pop("message")
                if self.closed:
                    raise ValueError("连接已结束。")
                self.created[key] = self.create(target, message, config)
            return {"ids": self.created[key]}
        if action in ("edit","delete"):
            return {"id":change_record(action,data,self.ensure_worker)}
        if action == "editData":
            with closing(agent.database()) as conn:
                row=conn.execute("SELECT * FROM jobs WHERE id=?", (data.get("id"),)).fetchone()
                if not row or agent.job_version(row)!=data.get("version") or row["status"] not in ("pending","failed","canceled"):
                    raise ValueError("记录已变化，请刷新。")
                return {"job":job_view(row)}
        if action == "list":
            size, page = data.get("size",150), data.get("page",1)
            if type(size) is not int or type(page) is not int or not 1<=size<=150 or page<1:
                raise ValueError("手机端每页可显示 1 至 150 条。")
            with closing(agent.database()) as conn:
                total = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]
                page = min(page,max(1,(total+size-1)//size))
                jobs = conn.execute("""SELECT * FROM jobs ORDER BY status IN ('pending','sending') DESC,
                    CASE WHEN status IN ('pending','sending') THEN due END, id DESC LIMIT ? OFFSET ?""",
                    (size,(page-1)*size))
                return {"jobs":[job_view(row,phone=True) for row in jobs], "total":total, "page":page}
        if action == "cancel" and type(data.get("id")) is int:
            with closing(agent.database()) as conn:
                count = (agent.cancel_rotation(conn, data["id"]) if data.get("rotation")
                         else agent.cancel_job(conn, data["id"],data.get("version") or ""))
            return {"info": f"已取消 {int(count)} 项待发任务。"}
        if action == "logout":
            self.expiry = 0
            return {"info": "已断开。"}
        raise ValueError("不支持此操作。")


class PairingServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *args):
        pass

    def respond(self, status=403, body=b"", content_type="text/plain; charset=utf-8"):
        if status == 403 and not body:
            body = "连接未通过验证。请在电脑上刷新配对码，再用系统相机扫码。".encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src data:; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        c = self.server.controller
        ip = ipaddress.ip_address(self.client_address[0])
        return (not c.closed and self.headers.get("Host") == c.host
                and (ip.is_loopback or any(ip in net for net in NETWORKS)))

    def do_GET(self):
        c = self.server.controller
        path = self.path.partition("?")[0]
        if not self.allowed() or path not in c.files:
            return self.respond()
        if self.client_address[0] != self.server.server_address[0]:
            c.stage = max(c.stage, 1 if path == "/" else 2)
        return self.respond(200, c.files[path],
                            "text/html; charset=utf-8" if path == "/" else "application/javascript; charset=utf-8")

    def do_POST(self):
        c = self.server.controller
        if self.allowed() and self.path == "/api" and self.client_address[0] != self.server.server_address[0]:
            c.stage = 3
        if (not self.allowed() or self.path != "/api" or self.headers.get("Origin") != c.url[:-1]
                or self.headers.get("Content-Type") != "application/octet-stream"):
            return self.respond()
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 40 <= size <= 16384:
                return self.respond()
            reply = c.transact(self.rfile.read(size), self.client_address[0])
        except (CryptoError, ValueError, PermissionError, TimeoutError):
            return self.respond()
        self.respond(200, reply, "application/octet-stream")
