"""R16 desktop end to end using a local simulated account and a temporary data folder."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from desktop_ui import Desktop, document
import wechat_agent as agent
from test_web_channel import fake_browser
from test_pc_fallback import DENIED
from wechat_web import Channel


def exercise(folder,out):
    with (patch.object(agent,"HOME",folder/"data"),
          patch.object(agent,"desktop",return_value=(2,"模拟微信未启动")) as windows,
          patch.object(agent,"run_desktop_script",side_effect=AssertionError("live operation"))):
        bridge=Desktop(None)
        bridge._web=Channel(fake_browser(folder/"browser"))
        with sync_playwright() as runtime:
            browser=runtime.chromium.launch(channel="chrome",headless=True)
            try:
                page=browser.new_page(viewport={"width":1190,"height":765})
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.set_default_timeout(6000)
                page.expose_function("invoke",bridge.request)
                page.set_content(document())
                page.evaluate("window.pywebview={api:{request:window.invoke}};window.dispatchEvent(new Event('pywebviewready'))")
                loc=page.locator
                wait=lambda text:expect(loc("#webState")).to_contain_text(text,timeout=16000)
                def capture(name):
                    if out:
                        page.wait_for_timeout(250)
                        page.screenshot(path=str(out/(name+".png")))
                expect(loc("#connection")).to_have_text("微信未启动")
                page.fill("#message","模拟消息")
                expect(loc("#webMode")).not_to_be_visible()
                page.click("#connect")
                page.click("#optionalWeb")
                expect(loc("#webInfo")).to_contain_text("扫码")
                capture("independent-login")
                page.click("#webStart")
                wait("已连接")
                expect(loc("#webName")).to_contain_text("模拟用户")
                page.click("#webEnter")
                expect(loc("#message")).to_have_value("模拟消息")
                with patch.object(bridge,"_hide_assistant",return_value=True) as park:
                    page.click("#hideAssistant")
                    page.click("#no")
                    park.assert_not_called()
                    page.click("#hideAssistant")
                    page.click("#yes")
                    expect(loc("#hideAssistant")).to_be_enabled()
                    park.assert_called_once()
                page.fill("#target","样例")
                page.click("#lookup")
                expect(loc(".webMatch")).to_have_count(3)
                capture("independent-contacts")
                loc(".webMatch").filter(has_text="样例同学").click()
                page.click("#check")
                expect(loc("#toast")).to_contain_text("网页版好友")
                page.click("#send")
                expect(loc("#summary")).to_contain_text("小雨")
                page.click("#no")
                expect(loc("#total")).to_have_text("共 0 条记录")
                page.click("#send")
                page.click("#yes")
                expect(loc("#body")).to_contain_text("网页版已返回发送成功")
                page.click("#close")
                page.fill("#message","排期消息")
                page.select_option("#repeat","cron")
                page.fill("#cron","0 9 * * 1-5")
                page.click("#create")
                expect(loc("#summary")).to_contain_text("独立任务")
                page.click("#yes")
                expect(loc("#total")).to_have_text("共 2 条记录")
                page.click("#replies")
                page.click("#raNew")
                page.fill("#raTarget","小雨")
                page.click("#raFind")
                loc("#raFound button").filter(has_text="样例同学").click()
                page.click("#raNoCooldown")
                page.fill("#raAnswer","收到")
                page.click("#raSave")
                expect(loc(".ra-rule")).to_contain_text("不冷却")
                loc(".ra-rule").get_by_text("试运行",exact=True).click()
                expect(loc("#summary")).not_to_contain_text("独立窗口")
                page.click("#yes")
                expect(loc(".ra-state")).to_have_text("试运行")
                capture("independent-replies")
                page.click("#close")
                page.select_option("#repeat","once")
                page.fill("#message","模拟来信")
                expect(loc("#webTipText")).to_contain_text("1 条监听",timeout=8000)
                capture("independent-main")
                page.click("#send")
                page.click("#yes")
                expect(loc("#body")).to_contain_text("网页版已返回发送成功")
                page.click("#close")
                page.wait_for_timeout(3000)
                page.click("#replies")
                loc("#raTabs").get_by_text("运行日志").click()
                expect(loc("#replyHost")).to_contain_text("试运行命中")
                page.click("#close")
                page.set_viewport_size({"width":920,"height":630})
                assert page.evaluate("document.body.scrollWidth<=innerWidth")
                page.click("#webMode")
                expect(loc("#total")).to_have_text("共 0 条记录")
                page.click("#webMode")
                expect(loc("#total")).to_have_text("共 3 条记录")
                page.click("#webStatus")
                page.click("#webStop")
                page.click("#yes")
                wait("未登录")
                page.click("#webEnter")
                expect(loc("#tabs")).to_contain_text("需处理")
                page.fill("#message","离线发送应停止")
                page.click("#send")
                expect(loc("#toast")).to_contain_text("扫码")
                page.set_viewport_size({"width":1190,"height":765})
                (folder/"browser"/"fixture.html").write_text(DENIED,encoding="utf-8")
                page.click("#webStatus")
                page.click("#webStart")
                wait("登录受限")
                expect(loc("#webInfo")).to_contain_text("无需再次扫码")
                expect(loc("#webStart")).not_to_be_visible()
                expect(loc("#webSteps")).not_to_be_visible()
                expect(loc("#pcLinks")).to_be_visible()
                assert bridge._web.host is None
                capture("login-denied")
                with (patch.object(bridge._main_tray,"park",side_effect=[ValueError("微信已隐藏"), True]) as park,
                      patch.object(bridge._main_tray,"status",return_value=True),
                      patch.object(bridge._main_tray,"restore",return_value=False)):
                    page.click("#pcPark")
                    page.click("#no")
                    park.assert_not_called()
                    page.click("#pcPark")
                    page.click("#yes")
                    expect(loc("#pcResult")).to_contain_text("微信已隐藏")
                    page.click("#pcPark")
                    page.click("#yes")
                    expect(loc("#mainTray")).to_have_text("恢复任务栏")
                    park.assert_called_with(verify=True)
                    expect(loc("#total")).to_have_text("共 0 条记录")
                    expect(loc("#message")).to_have_value("离线发送应停止")
                    page.click("#mainTray")
                    page.click("#mainTray")
                    page.click("#pcLinks")
                    expect(loc("#heading")).to_have_text("托盘会话")
                    expect(loc("#linkName")).to_have_value("样例同学")
                    page.click("#close")
                    expect(loc("#webMode")).not_to_be_visible()
                print("PASS blocked page closes, no implicit fallback, tray check confirmation, draft and queues preserved")
                assert all(call.args[0]["mode"]=="probe" for call in windows.call_args_list)
                assert not errors,errors
                print("PASS isolated desktop: scan, search, preview, send/cancel, cron, reply/listener, records, channel isolation")
            finally:
                browser.close()
                bridge._close()


if __name__=="__main__":
    out=Path(sys.argv[1]) if len(sys.argv)>1 else None
    if out:
        out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        exercise(Path(folder),out)
