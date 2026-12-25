"""No live desktop calls. All tests run with a temporary queue."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import wechat_agent as agent
import wechat_gui as gui
from wechat_instant import Tickets


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(agent, "HOME", Path(folder.name)))
        self.call = self.enterContext(patch.object(agent, "run_desktop_script", return_value=(2, "busy")))

    def test_one_use_visible_main_scope(self):
        import wechat_link
        name="模拟好友"
        tickets=Tickets()
        stored=dict(target=name,kind="friend",state="unavailable",ticket="b"*32,hwnd=4,process=1,checkedInfo="")
        wechat_link.write({name:stored})
        frame=dict(target=name,hwnd=80,pid=9,titleKey="c"*64,group=False,png="iVBORw0KGgoABC")
        sent=[]
        def fake(script,payload):
            self.assertNotIn("link",payload)
            if payload["mode"]=="current":
                self.assertIs(payload["manualMain"],True)
                return 0,json.dumps(frame)
            self.assertEqual(payload["manualMain"],dict(hwnd=80,pid=9))
            self.assertEqual(payload["titleKey"],"c"*64)
            sent.append(payload["message"])
            return 5,"ok"
        with patch.object(agent,"_run_script",side_effect=fake):
            def preview():
                return agent.main_preview(name,"模拟文字",tickets)["trayTicket"]
            def send(token,body="模拟文字"):
                return agent.send_now(target=name,message=body,instant=tickets,ticket=token)
            frame["target"]=name+"甲"
            with self.assertRaises(ValueError):
                preview()
            frame["target"]=name
            frame["group"]=True
            with self.assertRaises(ValueError):
                preview()
            frame["group"]=False
            key=preview()
            self.assertEqual(send(key,"不同文字")["status"],"failed")
            with self.assertRaises(ValueError):
                send(key)
            key=preview()
            wechat_link.write({name:dict(stored,ticket="a"*32)})
            self.assertEqual(send(key)["status"],"failed")
            self.assertFalse(sent)
            self.assertEqual(send(preview())["status"],"sent")
            self.assertEqual(sent,["模拟文字"])
            self.call.assert_not_called()

    def test_tray_confirmation_scope_and_expiration(self):
        tickets = Tickets()
        target = "示例用户"
        window = dict(target=target,kind="friend",route="recent",hwnd=45,pid=35,proof="a"*64,visible=False)
        info = dict(controls=True,target=target,instant=window)
        self.call.return_value = (0,json.dumps(info))
        with patch("wechat_instant.time.monotonic",return_value=100):
            preview = agent.prepare_from_ui(dict(target="示例",immediate=True),tickets)
            self.assertTrue(self.call.call_args.args[1]["instantProbe"])
            self.assertEqual(set(preview), {"target","trayRoute","controls","trayTicket"})
            token = preview["trayTicket"]
            with self.assertRaises(ValueError):
                Tickets().take(token,target)
        with patch("wechat_instant.time.monotonic",return_value=221):
            with self.assertRaisesRegex(ValueError,"过期"):
                agent.send_now(target=target,message="超时",instant=tickets,ticket=token)
        with closing(agent.database()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],0)
        with self.assertRaises(ValueError):
            tickets.preview(dict(info,instant=dict(window,visible=True)))
        lookup=agent.current_chat("示例",lookup=True,allow_controls=True,discover=True)
        self.assertNotIn("trayTicket",lookup)
        self.assertEqual(lookup["trayRoute"],"recent")
        self.call.return_value=(0,json.dumps(dict(target=target,controls=True)))
        agent.prepare_from_ui(dict(target=target,immediate=False),tickets)
        self.assertNotIn("instantProbe",self.call.call_args.args[1])

    def test_tray_retry_preserves_job_and_never_switches_windows(self):
        tickets = Tickets()
        target = "模拟联系人"
        window = dict(target=target,kind="friend",route="current",hwnd=35,pid=53,proof="4"*64,visible=False)
        preview = tickets.preview(dict(target=target,instant=window))
        with closing(agent.database()) as db:
            job=agent.add_job(db,target,"原有正文","now","once")
            with patch.object(agent,"_run_script",return_value=(3,"窗口状态变化")) as script:
                result=agent.send_now(job_id=job,instant=tickets,ticket=preview["trayTicket"])
                self.assertEqual(result["status"],"failed")
                self.assertEqual(result["id"],job)
                self.assertEqual(script.call_count,1)
                req=script.call_args.args[1]
                self.assertEqual(req["instantWindow"],window)
                self.assertTrue(req["exactOnly"] and req["immediate"] and req["background"])
                self.assertEqual(req["message"],"原有正文")
                self.call.assert_not_called()
                self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],1)

    def test_no_foreground_fallback(self):
        for mode in ("check", "send", "probe"):
            payload = dict(mode=mode, target="模拟好友")
            self.assertEqual(agent.desktop(payload), (2, "busy"))
            self.call.assert_called_once_with(agent.VISION_SCRIPT, dict(payload, background=True))
            self.call.reset_mock()
        agent.set_background(False)
        self.assertFalse(agent.background_enabled())
        agent.desktop({"mode":"probe"})
        self.call.assert_called_once_with(agent.VISION_SCRIPT, dict(mode="probe", background=True))
        agent.set_background(True)
        self.assertTrue(agent.background_enabled())

    def test_bound_recipient(self):
        key = "a"*64
        self.call.return_value = (3, "模拟标题不同")
        result = agent.send_now(target="模拟好友", message="模拟正文", title_key=key)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.call.call_args.args[1]["titleKey"], key)
        agent.send_now(job_id=result["id"])
        self.assertEqual(self.call.call_args.args[1]["titleKey"], key)
        self.assertEqual(self.call.call_args.args[1]["target"], "模拟好友")
        with closing(agent.database()) as db:
            agent.add_jobs(db, "模拟好友", "模拟定时", "now", "once", title_key=key)
            agent.run(db)
            self.assertEqual(self.call.call_args.args[1]["titleKey"], key)
            self.assertEqual(self.call.call_args.args[1]["target"], "模拟好友")
            with self.assertRaises(ValueError):
                agent.add_jobs(db, "模拟群", "模拟", "now", "once", mention="林", title_key=key)
        self.call.reset_mock()
        agent.set_background(False)
        self.assertEqual(agent.check_chat("模拟好友", title_key=key)[0], 3)
        self.call.assert_not_called()

    def test_short_name_preview_and_retry_guards(self):
        key="c"*64
        with patch.object(agent,"current_chat",return_value=dict(target="模拟好友🍼",titleKey=key)) as lookup:
            self.assertEqual(agent.recipient_preview("模拟")["titleKey"],key)
            lookup.assert_called_once_with("模拟",lookup=True,allow_controls=True)
            with self.assertRaises(ValueError):
                agent.recipient_preview("其他")
            with self.assertRaises(ValueError):
                agent.recipient_preview("模拟",True)
        with closing(agent.database()) as db:
            i=agent.add_job(db,"模拟","模拟正文","now","once")
            with db:
                db.execute("UPDATE jobs SET status='failed' WHERE id=?",(i,))
            for original,target in (("模拟","其他"),("其他","其他好友")):
                with self.assertRaises(ValueError):
                    agent.send_now(job_id=i,original=original,target=target,title_key=key)
            self.call.assert_not_called()
            self.assertEqual(db.execute("SELECT target FROM jobs WHERE id=?",(i,)).fetchone()[0],"模拟")

    def test_control_preview_is_exact_and_never_replaces_an_image_binding(self):
        info = {"target": "模拟好友", "controls": True}
        self.call.return_value = (0, json.dumps(info))
        self.assertEqual(agent.recipient_preview("模拟好友"), info)
        self.assertTrue(self.call.call_args.args[1]["allowControls"])
        self.assertEqual(agent.recipient_preview("模拟"), info)
        for fn in (lambda: agent.recipient_preview("其他"), lambda: agent.recipient_preview("模拟好友", True),
                   lambda: agent.current_chat("模拟好友", lookup=True),
                   lambda: agent.current_chat("模拟好友", title_key="a"*64)):
            with self.assertRaises(ValueError):
                fn()
        with closing(agent.database()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)

    def test_failed_short_name_preview_then_single_confirmed_retry(self):
        short = "模拟粉"
        full = short + "儿🍼"
        info = dict(target=full, titleKey="d"*64, png="iVBORw0KGgoAAA==", group=False)
        self.call.side_effect = [(2, "未找到"), (0, json.dumps(info)), (5, "模拟气泡确认")]
        with closing(agent.database()) as db:
            job = agent.add_job(db, short, "模拟正文", "now", "once")
            with db:
                db.execute("UPDATE jobs SET status='failed' WHERE id=?", (job,))
            with self.assertRaisesRegex(ValueError, "未找到"):
                agent.recipient_preview(short)
            preview = agent.recipient_preview(short)
            self.assertEqual(preview, info)
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job,)).fetchone()
            self.assertEqual((row["status"], row["target"], row["title_key"]), ("failed", short, ""))
            retry = dict(job_id=job, original=short, target=preview["target"], title_key=preview["titleKey"])
            result = agent.send_now(**retry)
            self.assertEqual((result["id"], result["status"]), (job, "sent"))
            with self.assertRaises(ValueError):
                agent.send_now(**retry)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 1)
        calls = [call.args[1] for call in self.call.call_args_list]
        self.assertEqual([item["mode"] for item in calls], ["lookup", "lookup", "send"])
        self.assertEqual(calls[-1]["target"], full)
        self.assertEqual(calls[-1]["titleKey"], info["titleKey"])
        self.assertEqual(calls[-1]["message"], "模拟正文")

    def test_draft_grant_is_single_use_and_bound_to_job(self):
        with closing(agent.database()) as db:
            job_id = agent.add_job(db, "模拟甲", "模拟草稿", "now", "minutely")
            job = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            grant = agent.draft_grant(job)
            self.assertNotEqual(grant, agent.draft_grant(dict(job, message="内容变化")))
            grant.touch()
            self.call.return_value = (0, "模拟提交")
            agent.run(db)
            self.assertTrue(self.call.call_args.args[1]["allowIdenticalDraft"])
            self.assertFalse(grant.exists())
            with db:
                db.execute("UPDATE jobs SET due=? WHERE id=?", (job["due"], job_id))
            agent.run(db)
            self.assertNotIn("allowIdenticalDraft", self.call.call_args.args[1])


class ImmediateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(agent, "HOME", Path(folder.name)))
        self.enterContext(patch.object(agent, "run_desktop_script", side_effect=AssertionError("real call")))
        self.send = self.enterContext(patch.object(agent, "desktop", return_value=(5, "模拟气泡确认")))
        self.db = self.enterContext(closing(agent.database()))

    def status(self, job_id):
        return self.db.execute("SELECT status FROM jobs WHERE id=?", (job_id,)).fetchone()[0]

    def test_send_and_double_click(self):
        args = dict(target="模拟群", message="仅模拟", mention="@成员")
        result = agent.send_now(**args)
        self.assertEqual(self.status(result["id"]), "sent")
        self.send.assert_called_once_with(dict(mode="send", target="模拟群", message="仅模拟",
                                               mention="成员", immediate=True))
        with self.assertRaises(ValueError):
            agent.send_now(**args)
        with self.assertRaises(ValueError):
            agent.send_now(job_id=result["id"])
        self.assertEqual(self.send.call_count, 1)

    def test_no_send_login_check(self):
        root = tk.Tk()
        root.withdraw()
        self.send.return_value = (0, "模拟核对")
        app = gui.App(root)
        self.addCleanup(app.close)
        for _ in range(200):
            root.update()
            if not app.checking:
                break
            time.sleep(.01)
        app.check_self.invoke()
        for _ in range(200):
            root.update()
            if not app.testing:
                break
            time.sleep(.01)
        self.assertIn("本次未发送", app.test_status.get())
        self.assertEqual([call.args[0]["mode"] for call in self.send.call_args_list], ["probe", "check"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 0)

    def test_existing(self):
        old = agent.add_job(self.db, "模拟甲", "旧任务", "now", "once")
        future = agent.add_job(self.db, "模拟乙", "计划任务", "now", "once")
        with self.db:
            self.db.execute("UPDATE jobs SET due=1,status='failed' WHERE id=?", (old,))
            self.db.execute("UPDATE jobs SET due=due+3600 WHERE id=?", (future,))
        self.assertEqual(agent.send_now(job_id=old)["id"], old)
        self.assertEqual(self.status(future), "pending")
        agent.send_now(job_id=future)
        self.assertEqual(self.status(future), "sent")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 2)
        self.assertEqual(self.send.call_count, 2)

    def test_no_late_retries(self):
        for code, status in [(0, "submitted"), (2, "failed"), (3, "failed"), (4, "review")]:
            self.send.return_value = code, "模拟结果"
            result = agent.send_now(target="模拟昵称", message=str(code))
            self.assertEqual(self.status(result["id"]), status)
            if status != "failed":
                with self.assertRaises(ValueError):
                    agent.send_now(job_id=result["id"])
        agent.run(self.db, sender=self.send)
        self.assertEqual(self.send.call_count, 4)

    def test_skip_recurring_and_canceled(self):
        recurring = agent.add_job(self.db, "模拟", "定时", "now", "daily")
        canceled = agent.add_job(self.db, "模拟", "取消", "now", "once")
        agent.cancel_job(self.db, canceled)
        for job in (recurring, canceled):
            with self.assertRaises(ValueError):
                agent.send_now(job_id=job)
        self.send.assert_not_called()

    def test_buttons(self):
        root = tk.Tk()
        root.withdraw()
        app = gui.App(root)
        self.addCleanup(app.close)
        def settle():
            for _ in range(200):
                root.update()
                if not app.running_job and not app.checking:
                    return
                time.sleep(.01)
            self.fail("GUI timed out")
        settle()
        app.enter()
        self.send.reset_mock()
        app.time.set("2000-01-01 00:00")
        app.target.set("模拟好友")
        app.message.insert("1.0","离线模拟")
        with patch.object(gui.messagebox, "askokcancel",return_value=False):
            app.send_button.invoke()
            self.send.assert_not_called()
        with patch.object(gui.messagebox, "askokcancel",return_value=True):
            self.send.return_value = (2, "模拟窗口未打开")
            app.send_button.invoke()
            app.send_button.invoke()
            settle()
            self.assertEqual(self.send.call_count, 1)
            self.assertIn("未发送", app.feedback.get())
            self.send.return_value = (5, "模拟确认")
            app.retry.invoke()
            settle()
            self.assertEqual(self.send.call_count, 2)
            self.assertIn("已发送", app.feedback.get())
            self.assertTrue(app.retry.instate(["disabled"]))
            self.assertEqual(len(app.rows), 1)


if __name__ == "__main__":
    unittest.main()
