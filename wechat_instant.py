"""Short-lived recipient confirmations scoped to a single desktop or paired phone."""
import re
import secrets
import threading
import time


class Tickets:
    def __init__(self):
        self._pending = {}
        self._lock = threading.Lock()

    @staticmethod
    def describe(info):
        name, ref = info["target"], info["instant"]
        mode = ref["route"]
        if (mode not in ("current", "recent", "independent", "picture","bound","main")
                or (mode in ("bound","main") and not re.fullmatch("[a-f0-9]{32}",ref.get("binding","")))
                or (mode=="main" and (not ref["visible"] or ref.get("legacy") or
                    not re.fullmatch("[a-f0-9]{64}",ref.get("bodyHash",""))))
                or any(type(ref[k]) is not int or ref[k] <= 0 for k in ("hwnd","pid"))
                or ref["target"] != name or not re.fullmatch("[a-f0-9]{64}",ref["proof"])
                or ref.get("kind") not in ("group","friend")
                or type(ref.get("legacy", False)) is not bool or (ref.get("legacy") and mode == "picture")
                or type(ref["visible"]) is not bool
                or type(ref.get("minimized",False)) is not bool
                or ref.get("minimized",False) != (mode in ("current","recent") and ref["visible"])):
            raise ValueError("Invalid recipient reference")
        preview = dict(target=name, controls=True, trayRoute=mode)
        if ref.get("legacy"):
            preview["trayProvider"] = "MSAA"
        if ref.get("minimized"):
            preview["trayMinimized"]=True
        if mode in ("picture","main"):
            if not re.fullmatch("iVBORw0KGgo[A-Za-z0-9+/=]+", info["png"]):
                raise ValueError("Missing title preview")
            preview["png"] = info["png"]
        return preview

    def preview(self, info):
        preview = self.describe(info)
        ref = info["instant"]
        # Only the exact window reference and proof survive until confirmation.
        # Never store the title image, conversation contents or the message body.
        window = {k: ref[k] for k in ("route","target","kind","hwnd","pid","proof","visible")}
        if ref.get("legacy"):
            window["legacy"] = True
        if ref.get("minimized"):
            window["minimized"]=True
        if ref["route"]=="main":
            window["bodyHash"]=ref["bodyHash"]
        if ref["route"] in ("bound","main"):
            window["binding"]=ref["binding"]
        token = secrets.token_urlsafe(24)
        now = time.monotonic()
        with self._lock:
            self._pending = {k:v for k,v in self._pending.items() if v[0] > now}
            if len(self._pending) >= 16:
                self._pending.pop(next(iter(self._pending)))
            self._pending[token] = (now+120,window)
        return dict(preview,trayTicket=token)

    def take(self, token, name):
        with self._lock:
            item = self._pending.pop(token,None) if isinstance(token,str) else None
        if not item or item[0] <= time.monotonic() or item[1]["target"] != name:
            raise ValueError("托盘核对已过期或收件人有变化，请重新点击立即发送。")
        return item[1]
