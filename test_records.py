"""Isolated job changes and opt-in state. No live windows, scheduler or contacts."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import wechat_agent as agent
import wechat_mobile as mobile
import wechat_resident as resident


class Isolated(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.enterContext(patch.object(agent, "HOME", Path(directory.name)))
        self.driver = self.enterContext(patch.object(agent, "_run_script", side_effect=AssertionError("live call")))
        self.db = agent.database()
        self.addCleanup(self.db.close)
        self.future = mobile.stamp(time.time() + 7200)

    def row(self, index):
        return self.db.execute("SELECT * FROM jobs WHERE id=?", (index,)).fetchone()

    def update(self, index, **values):
        job = mobile.job_view(self.row(index))
        data = dict(id=index, version=job["version"], confirmed=True, target=job["target"],
                    message="调整后的正文", time=self.future, repeat="once", mention=job["mention"],
                    titleKey=job["title_key"])
        data.update(values)
        return data

    def set_state(self, index, status):
        with self.db:
            self.db.execute("UPDATE jobs SET status=? WHERE id=?", (status,index))


class Records(Isolated):
    def test_pages_beyond_first_150_and_empty_last_page(self):
        phone = mobile.Controller.__new__(mobile.Controller)
        phone.ensure_worker = None
        with self.db:
            self.db.executemany("""INSERT INTO jobs(target,message,due,repeat_seconds,status)
                VALUES('模拟','模拟正文',?,0,'sent')""", ((t,) for t in range(1,202)))
        for size in (5,10,20,100,37,150):
            seen = []
            for page in range(1, (201+size-1)//size + 1):
                result = phone.dispatch(dict(action="list",size=size,page=page))
                self.assertEqual(result["total"],201)
                self.assertLessEqual(len(result["jobs"]),size)
                self.assertTrue(all(not job["message"] for job in result["jobs"]))
                seen.extend(j["id"] for j in result["jobs"])
            self.assertEqual(seen,list(range(201,0,-1)))
        item = phone.dispatch(dict(action="list",size=100,page=3))["jobs"][0]
        phone.dispatch(dict(action="delete",id=item["id"],version=item["version"],confirmed=True))
        result = phone.dispatch(dict(action="list",size=100,page=3))
        self.assertEqual((result["total"],result["page"],len(result["jobs"])), (200,2,100))
        for size in (0, -1, 1.5, True, 151):
            with self.assertRaises(ValueError):
                phone.dispatch(dict(action="list",size=size,page=1))

    def test_conflicting_operations(self):
        i = agent.add_job(self.db, "模拟甲", "原文", self.future, "once")
        old = self.update(i)
        permission = agent.draft_grant(self.row(i))
        permission.touch()
        install = Mock()
        with self.assertRaises(RuntimeError):
            mobile.change_record("edit", old, Mock(side_effect=RuntimeError("安装失败")))
        self.assertTrue(permission.exists())
        self.assertEqual(self.row(i)["message"], "原文")
        self.assertEqual(i, mobile.change_record("edit", old, install))
        install.assert_called_once_with()
        self.assertFalse(permission.exists())
        for act in ("edit", "delete"):
            with self.assertRaisesRegex(ValueError, "已变化"):
                mobile.change_record(act, old)
        with self.assertRaises(ValueError):
            agent.send_now(job_id=i, version=old["version"])
        with self.assertRaises(ValueError):
            agent.cancel_job(self.db, i, old["version"])
        self.assertEqual(self.row(i)["status"], "pending")
        self.assertEqual(self.row(i)["message"], "调整后的正文")
        self.driver.assert_not_called()
        mobile.change_record("delete", self.update(i), install)
        self.assertIsNone(self.row(i))
        install.assert_called_once_with()
        with self.assertRaisesRegex(ValueError,"删除"):
            mobile.change_record("delete",old)

    def test_busy_and_in_flight(self):
        i = agent.add_job(self.db, "模拟甲", "原文", self.future, "once")
        with agent.worker_lock() as acquired:
            self.assertTrue(acquired)
            for act in ("edit", "delete"):
                with self.assertRaisesRegex(ValueError,"正在处理"):
                    mobile.change_record(act, self.update(i))
        self.set_state(i, "sending")
        for act in ("edit", "delete"):
            with self.assertRaisesRegex(ValueError,"正在发送"):
                mobile.change_record(act, self.update(i))

    def test_monthly_anchor_and_preview(self):
        start = mobile.stamp(time.time()+90*86400)
        i = agent.add_job(self.db, "模拟甲", "下季度开始", start, "monthly")
        original = self.row(i)
        data = self.update(i,repeat="cron",cron=original["cron"])
        self.assertEqual(mobile.fields(data)[1][0], start)
        with self.assertRaisesRegex(ValueError, "时间已变化"):
            mobile.change_record("edit",dict(data,firstDue=self.future))
        mobile.change_record("edit",dict(data,firstDue=start))
        self.assertEqual(self.row(i)["due"],original["due"])

    def test_requeue_and_results(self):
        i = agent.add_job(self.db, "模拟甲", "原文", self.future, "once")
        for status in ("failed", "canceled"):
            self.set_state(i, status)
            for changes in ({"time":"now"},{"time":"2000-01-01 08:00"},{"confirmed":False}):
                with self.assertRaises(ValueError):
                    mobile.change_record("edit", self.update(i, **changes))
            self.assertEqual(self.row(i)["status"],status)
            mobile.change_record("edit", self.update(i, repeat="cron",cron="0 9 * * MON-FRI"))
            row = self.row(i)
            self.assertEqual((row["status"], row["cron"]), ("pending","0 9 * * MON-FRI"))
            self.assertGreater(row["due"],time.time())
        for status in ("sent", "submitted", "review"):
            self.set_state(i, status)
            self.assertFalse(mobile.job_view(self.row(i))["editable"])
            with self.assertRaises(ValueError):
                mobile.change_record("edit", self.update(i))
        mobile.change_record("delete",self.update(i))
        self.assertIsNone(self.row(i))
        self.driver.assert_not_called()

    def test_single_rotation_member(self):
        i, j = agent.add_jobs(self.db,"模拟组","值班",self.future,"once",rotation=["甲","乙"], cycle=True)
        other = dict(self.row(j))
        with self.assertRaises(ValueError):
            mobile.change_record("edit",self.update(i,target="其他群"))
        mobile.change_record("edit",self.update(i,mention="丙"))
        row = self.row(i)
        self.assertEqual((row["mention"],row["rotation_id"],row["repeat_seconds"]),("丙",i,1209600))
        mobile.change_record("delete",self.update(i))
        self.assertIsNone(self.row(i))
        self.assertEqual(other,dict(self.row(j)))
        self.assertEqual(agent.cancel_rotation(self.db,i),1)

    def test_duplicate_and_title(self):
        key="b"*64
        i = agent.add_jobs(self.db,"模拟甲","新通知",self.future,"once",title_key=key)[0]
        agent.add_job(self.db,"模拟甲","调整后的正文",self.future,"once")
        for invalid in ({"titleKey":""},{"target":"模拟乙"},{"titleKey":"a"*64},{}):
            with self.assertRaises(ValueError):
                mobile.change_record("edit",self.update(i,**invalid))
        self.assertEqual(self.row(i)["title_key"],key)
        mobile.change_record("edit",self.update(i,target="模拟乙",titleKey="",unbind=True))
        self.assertEqual(self.row(i)["title_key"],"")
        self.assertEqual(self.row(i)["target"],"模拟乙")


class Residency(Isolated):
    def test_no_launch_or_polling_on_known_hidden_window(self):
        service=resident.Resident()
        self.assertFalse(service.status()["enabled"])
        agent.set_background(False)
        agent.set_resident(True)
        self.assertTrue(agent.background_enabled())
        with self.assertRaises(ValueError):
            agent.set_background(False)
        self.assertEqual(agent.desktop({"mode":"open"})[0],0)
        self.driver.assert_not_called()
        with (patch.object(resident,"observe",return_value="available") as observe,
              patch.object(agent,"desktop",return_value=(0,json.dumps(dict(handle=42,pid=43,state="ready")))) as verify):
            self.assertEqual(service.status()["state"],"ready")
            self.assertEqual(service.status()["state"],"ready")
            verify.assert_called_once_with({"mode":"inspect","stayCheck":True})
            for state in ("using","blocked","minimized","tray","tray"):
                observe.return_value=state
                self.assertEqual(service.status(force=True)["state"],state)
            self.assertEqual(verify.call_count,1)
            observe.return_value="available"
            self.assertEqual(service.status()["state"],"ready")
            self.assertEqual(verify.call_count,2)
            service=resident.Resident()
            self.assertEqual(service.status()["state"],"ready")
            agent.set_resident(False)
            self.assertEqual(service.status()["state"],"off")
            self.assertEqual(service.handle,0)
            self.assertTrue(agent.background_enabled())
        self.driver.assert_not_called()

    def test_invalid_handle_and_retry(self):
        agent.set_resident(True)
        service=resident.Resident()
        with (patch.object(resident,"observe",return_value="unknown"),
              patch.object(agent,"desktop",return_value=(0,'{"pid":0,"handle":42,"state":"ready"}')) as verify):
            self.assertEqual(service.status()["state"],"unknown")
            self.assertEqual(service.status()["state"],"unknown")
            self.assertEqual(verify.call_count,1)
            self.assertEqual(service.status(force=True)["state"],"unknown")
            self.assertEqual(verify.call_count,2)
            self.assertEqual(service.handle,0)


if __name__ == "__main__":
    unittest.main()
