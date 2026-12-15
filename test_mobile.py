"""Run with Python 3.13, Playwright, zxing-cpp, Pillow and local Chrome. No external sends."""
import tempfile
import tkinter as tk
from unittest.mock import patch
from contextlib import closing
from PIL import Image
import zxingcpp
from playwright.sync_api import sync_playwright, expect
import wechat_agent as agent
import wechat_gui as gui
import wechat_mobile as mobile
from pathlib import Path


def exercise(folder):
    with (patch.object(agent, "HOME", Path(folder)),
          patch.object(mobile, "addresses", return_value=["127.0.0.1"]),
          patch.object(gui, "install_background"),
          patch.object(gui.App, "launch_from_phone", return_value="查看官方窗口") as launch,
          patch.object(agent, "desktop", return_value=(2, "请扫码")) as probe,
          patch.object(agent, "check_chat", return_value=(0, "已核对")) as check):
        root = tk.Tk()
        root.withdraw()
        app = gui.App(root)
        try:
            root.update()
            app.pair_button.invoke()
            c = app.phone
            assert c and c.qr and c.local_ok and c.stage == 0
            img = Path(folder) / "qr.png"
            c.qr.save(str(img), scale=4)
            link = zxingcpp.read_barcode(Image.open(img)).text
            assert link == c.link
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                page = browser.new_page(viewport={"width":390, "height":844}, is_mobile=True, has_touch=True)
                page.set_default_timeout(6000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(c.url)
                page.get_by_text("电脑连接正常，请扫描配对码").wait_for()
                assert not c.peer and c.link == link
                page.goto(link)
                def wait(selector):
                    page.locator(selector).wait_for()
                def click(name):
                    page.locator("#"+name).click()
                def fill(name, text):
                    page.locator("#"+name).fill(text)
                def choose(name, value):
                    page.locator("#"+name).select_option(value)
                wait("#launch")
                assert "#" not in page.url and c.peer and not c.link
                click("launch")
                expect(page.locator("#feedback")).to_contain_text("官方")
                assert launch.call_count == 1
                probe.return_value = (0,"已登录")
                click("probe")
                wait("#badge.ok")
                fill("target","无备注昵称")
                click("check")
                expect(page.locator("#feedback")).to_contain_text("未发送")
                check.assert_called_once_with("无备注昵称",False)
                fill("message","仅模拟")
                choose("repeat","cron")
                fill("cron","30 9 * * 1-5")
                click("submit")
                wait("#preview")
                assert "09:30" in page.inner_text("#preview")
                click("submit")
                wait(".row")
                click("new")
                fill("target","模拟群")
                choose("mode","rotate")
                fill("members","甲\n乙\n丙")
                fill("message","模拟轮换")
                click("submit")
                wait("#preview")
                assert "@丙" in page.inner_text("#preview")
                click("submit")
                wait(".row:nth-child(4)")
                page.get_by_text("取消整组轮换").first.click()
                expect(page.locator(".row button")).to_have_count(1)
                for width in (320,390,768,1200):
                    page.set_viewport_size({"width":width,"height":800})
                    for view in ("new","history"):
                        click(view)
                        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"),width
                replay = browser.new_page()
                replay.goto(link)
                replay.get_by_text("连接失效或已被使用").wait_for(timeout=6000)
                replay.close()
                page.reload()
                wait("#badge.ok")
                fill("target","立即发送模拟群")
                choose("mode","mention")
                fill("mention","小林")
                fill("message","只用于离线模拟")
                fill("when","2000-01-01T12:00")
                with patch.object(agent,"desktop",return_value=(2,"模拟未登录")) as send:
                    click("sendNow")
                    expect(page.locator("#feedback")).to_contain_text("未发送")
                    assert send.call_count==1
                    assert send.call_args.args[0]["mention"]=="小林"
                    send.return_value=(5,"模拟核对成功")
                    page.locator(".row").filter(has_text="立即发送模拟群").get_by_text("立即发送", exact=True).click()
                    expect(page.locator("#feedback")).to_contain_text("已发送")
                    assert send.call_count==2
                    expect(page.locator(".row")).to_have_count(5)
                    expect(page.locator(".row").filter(has_text="立即发送模拟群").locator("button")).to_have_count(0)
                click("logout")
                page.get_by_text("已断开连接").wait_for()
                assert not errors, errors
                browser.close()
            with closing(agent.database()) as db:
                assert db.execute("SELECT COUNT(*) FROM jobs WHERE status='canceled'").fetchone()[0]==3
                assert db.execute("SELECT COUNT(*) FROM jobs WHERE status='pending'").fetchone()[0]==1
            assert all(call.args[0]["mode"] == "probe" for call in probe.call_args_list)
            print("PASS QR, login states, nickname, checking, cron, rotation, cancel, mobile widths, replay, logout")
        finally:
            app.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        exercise(folder)
