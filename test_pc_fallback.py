"""R16. No Weixin or public site. Synthetic failures, private WebView and dummy taskbar."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from desktop_ui import Desktop
import wechat_agent as agent
from wechat_web import Channel
from test_web_channel import fake_browser

DENIED = """<!doctype html><meta charset="utf-8">
<div><p>为了保障你的账号安全，暂不支持使用网页版微信。你可以前往<br>
微信官网 https://weixin.qq.com/ 下载客户端登录。</p></div>"""


class Fallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.page = Path(cls.storage.name)/"fixture.html"
        cls.factory = staticmethod(fake_browser(Path(cls.storage.name)))

    @classmethod
    def tearDownClass(cls):
        cls.storage.cleanup()

    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        self.enterContext(patch.object(agent, "HOME", Path(root)))
        self.enterContext(patch.object(agent,"desktop",side_effect=AssertionError("desktop operation")))
        self.enterContext(patch.object(agent,"_run_script",side_effect=AssertionError("real PowerShell operation")))
        self.channel = Channel(self.factory,background=False)
        self.addCleanup(self.channel.close)

    def observe(self, html):
        self.page.write_text(html,encoding="utf-8")
        self.channel.request("start",{})
        for _ in range(18):
            self.channel.tick()
            if self.channel.state!="loading":
                break
            time.sleep(.15)
        return self.channel.request("status",{})

    def test_plain_denial(self):
        r = self.observe(DENIED)
        self.assertEqual(r["state"],"blocked")
        self.assertFalse(r["connected"])
        self.assertIsNone(self.channel.host)
        self.assertEqual(self.channel.request("jobs",{}),[])
        for op in ("start","prepare","lookup"):
            with self.assertRaisesRegex(ValueError,"不支持"):
                self.channel.request(op,{"target":"模拟好友"})
        self.assertFalse((agent.HOME/"jobs.sqlite3").exists())

    def test_wrapped_denial(self):
        self.assertEqual(self.observe(DENIED.replace("暂不支持","暂 不<br>支<span>持</span>"))["state"],"blocked")

    def test_english(self):
        r=self.observe("<p>Account is unable to use WeChat for Web. Use WeChat for Windows or Mac instead.</p>")
        self.assertEqual(r["state"],"blocked")

    def test_login_alert(self):
        r=self.observe('<meta charset="utf-8"><script>alert("暂不支持使用网页版微信")</script>')
        self.assertEqual(r["state"],"blocked")

    def test_normal_qr_not_denied(self):
        r=self.observe('<div style="display:none">暂不支持使用网页版微信</div><div class="qrcode">QR</div>')
        self.assertEqual(r["state"],"scan")

    def test_login_timeout_is_not_denial(self):
        bridge = Mock()
        bridge.call.return_value = {"state":"loading"}
        self.channel.factory = lambda: bridge
        self.channel.request("start",{})
        self.channel.loading_since -= 47
        self.channel.tick()
        self.assertEqual(self.channel.state,"unavailable")
        bridge.close.assert_called_once()

    def test_blocked_mid_request(self):
        bridge = Mock()
        bridge.call.side_effect = [{"state":"ready","session":"test"},{"ok":True},{"state":"blocked"}]
        self.channel.factory = lambda: bridge
        self.channel.request("start",{})
        self.channel.tick()
        with self.assertRaisesRegex(ValueError,"不支持"):
            self.channel.request("lookup",{"target":"模拟好友"})
        self.assertFalse(self.channel.session)
        self.assertEqual(self.channel.state,"blocked")
        bridge.close.assert_called_once()

    def test_confirm_required(self):
        desktop=Desktop(None)
        self.addCleanup(desktop._close)
        with patch.object(desktop._main_tray,"park",return_value=True) as park:
            self.assertIn("error",desktop.request("verifiedTray",{}))
            park.assert_not_called()
            self.assertEqual(desktop.request("verifiedTray",{"confirmed":True}),{"value":True})
            park.assert_called_once_with(verify=True)


if __name__=="__main__":
    unittest.main()
