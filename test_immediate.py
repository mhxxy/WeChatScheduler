"""No live desktop calls. All tests run with a temporary queue."""
from contextlib import closing
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import wechat_agent as agent
import wechat_gui as gui


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(agent, "HOME", Path(folder.name)))
        self.call = self.enterContext(patch.object(agent, "run_desktop_script", return_value=(2, "busy")))

    def test_no_foreground_fallback(self):
        for mode in ("check", "send", "probe"):
            payload = dict(mode=mode, target="模拟好友")
            self.assertEqual(agent.desktop(payload), (2, "busy"))
            self.call.assert_called_once_with(agent.VISION_SCRIPT, dict(payload, background=True))
            self.call.reset_mock()
        agent.set_background(False)
        self.assertFalse(agent.background_enabled())
        agent.set_background(True)
        self.assertTrue(agent.background_enabled())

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
