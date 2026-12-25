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
          patch.object(agent,"recipient_preview",return_value={}) as prepare,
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
                confirmations=[]
                def handle_dialog(dialog):
                    if "已通过后台控件" in dialog.message or "微信主窗口保持隐藏" in dialog.message:
                        confirmations.append(dialog.message)
                        dialog.dismiss()
                    else:
                        dialog.accept()
                page.on("dialog", handle_dialog)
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
                click("replies")
                click("raNew")
                choose("raKind","group")
                fill("raTarget","模拟协作群")
                fill("raAnswer","已收到")
                fill("raCooldown","20")
                expect(page.locator("#raCooldownHelp")).to_contain_text("整个群每 20 分钟")
                expect(page.locator("#raCooldownHelp")).to_contain_text("10:20")
                fill("raCooldown","0")
                expect(page.locator("#raCooldownHelp")).to_contain_text("不冷却")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                click("raSave")
                expect(page.locator('.ra-state')).to_have_text('已关闭')
                expect(page.locator('.ra-policy')).to_contain_text('0 分钟 · 不冷却')
                page.locator('.ra-rule').get_by_text('编辑',exact=True).click()
                expect(page.locator('#raCooldown')).to_have_value('0')
                fill("raCooldown","20")
                click("raSave")
                expect(page.locator('.ra-policy')).to_contain_text('整个群每 20 分钟')
                page.locator('.ra-rule').get_by_text('启用',exact=True).click()
                expect(page.locator('.ra-state')).to_have_text('已启用')
                page.locator('.ra-rule').get_by_text('暂停',exact=True).click()
                expect(page.locator('.ra-state')).to_have_text('已关闭')
                page.locator('.ra-rule').get_by_text('删除',exact=True).click()
                expect(page.locator('.ra-rule')).to_have_count(0)
                click("new")
                with patch.object(agent,"current_chat",return_value={
                    "target":"模拟好友","titleKey":"a"*64,"group":False,
                    "png":"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}):
                    fill("target","模拟")
                    click("lookup")
                    wait("#found")
                    click("useChat")
                    expect(page.locator("#target")).to_have_value("模拟好友")
                    expect(page.locator("#target")).not_to_be_editable()
                    click("lookup")
                    expect(page.locator("#target")).to_be_editable()
                with patch.object(agent,"current_chat",return_value=dict(target="模拟好友🍼",controls=True,
                                  trayProvider="MSAA",trayRoute="recent")) as lookup, patch.object(agent,"send_now") as instant:
                    fill("target","模拟")
                    click("lookup")
                    expect(page.locator("#target")).to_have_value("模拟好友🍼")
                    expect(page.locator("#target")).to_be_editable()
                    assert lookup.call_args.kwargs["discover"] and lookup.call_args.kwargs["allow_controls"]
                    instant.assert_not_called()
                fill("target","无备注昵称")
                click("check")
                expect(page.locator("#feedback")).to_contain_text("未发送")
                check.assert_called_once_with("无备注昵称",False)
                fill("message","仅模拟")
                prepare.return_value={"controls":True,"target":"无备注昵称"}
                click("sendNow")
                expect(page.locator("#sendNow")).to_be_enabled()
                assert len(confirmations)==1 and "无备注昵称" in confirmations[0]
                prepare.return_value=dict(controls=True,target="无备注昵称🍼",trayTicket="phone",trayRoute="recent",trayProvider="MSAA")
                click("sendNow")
                expect(page.locator("#sendNow")).to_be_enabled()
                assert len(confirmations)==2 and "无备注昵称🍼" in confirmations[1] and "标记为已读" in confirmations[1]
                assert "Windows 辅助接口" in confirmations[1]
                expect(page.locator("#message")).to_have_value("仅模拟")
                prepare.return_value={}
                choose("repeat","cron")
                fill("cron","30 9 * * 1-5")
                page.locator("#cronTip button").click()
                expect(page.locator(".cronGrid")).to_contain_text("周一至周五")
                page.locator(".toolClose").click()
                click("submit")
                wait("#preview")
                assert "09:30" in page.inner_text("#preview")
                click("submit")
                wait(".row")
                page.locator(".row").first.get_by_text("编辑任务").click()
                expect(page.locator("#editCron")).to_have_value("30 9 * * 1-5")
                fill("editMessage","模拟修改")
                click("editSave")
                expect(page.locator("#editSave")).to_have_text("确认保存修改")
                click("editSave")
                expect(page.locator("#feedback")).to_contain_text("已更新")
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
                expect(page.locator(".row > button")).to_have_count(1)
                expect(page.locator(".row .cronReadout")).to_contain_text("周一至周五 09:30")
                page.locator(".pageSizes").select_option("custom")
                page.locator(".sizeForm input").fill("2")
                page.locator(".sizeForm button").click()
                expect(page.locator("#jobPage")).to_have_text("1 / 2")
                click("nextPage")
                expect(page.locator("#jobPage")).to_have_text("2 / 2")
                page.locator(".pageSizes").select_option("10")
                expect(page.locator(".row")).to_have_count(4)
                for width in (320,390,768,1200):
                    page.set_viewport_size({"width":width,"height":800})
                    for view in ("new","history","replies"):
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
                prepare.return_value=dict(target="立即发送模拟群一",titleKey="g:"+"d"*64,group=True,
                    png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
                with patch.object(agent,"desktop",return_value=(2,"模拟未登录")) as send:
                    click("sendNow")
                    wait("#recipientDialog")
                    click("declineRecipient")
                    assert send.call_count==0
                    click("sendNow")
                    click("acceptRecipient")
                    expect(page.locator("#feedback")).to_contain_text("未发送")
                    assert send.call_count==1
                    assert send.call_args.args[0]["target"]=="立即发送模拟群一"
                    assert send.call_args.args[0]["titleKey"]=="g:"+"d"*64
                    assert send.call_args.args[0]["mention"]=="小林"
                    send.return_value=(5,"模拟核对成功")
                    page.locator(".row").filter(has_text="立即发送模拟群").get_by_text("立即发送", exact=True).click()
                    expect(page.locator("#feedback")).to_contain_text("已发送")
                    assert send.call_count==2
                    expect(page.locator(".row")).to_have_count(5)
                    result_row=page.locator(".row").filter(has_text="立即发送模拟群")
                    expect(result_row.get_by_text("立即发送",exact=True)).to_have_count(0)
                    expect(result_row.get_by_text("编辑任务")).to_have_count(0)
                    result_row.get_by_text("删除记录").click()
                    expect(page.locator(".row")).to_have_count(4)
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
