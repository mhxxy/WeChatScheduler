"""No real processes or windows. Exercise the worker with old tray settings."""
from itertools import product
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import wechat_agent as agent


MODES = ("probe", "inspect", "lookup", "current", "recheck", "check",
         "send", "inbox", "verify", "open")


class SilentWorker(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(agent, "HOME", home))
        (home / "tray.optin").touch()  # A previous installation opted into recovery.
        self.script = self.enterContext(patch.object(agent, "_run_script"))
        # A rollback to the old dispatcher must fail before consuming the fake HWND.
        self.enterContext(patch.object(agent, "TrayWindow", create=True,
                                       side_effect=AssertionError("unexpected tray access")))

    def test_old_preference_never_adds_window_controls(self):
        for mode, background in product(MODES, (True, False)):
            with self.subTest(mode=mode, background=background):
                agent.set_background(background)
                self.script.reset_mock()
                self.script.return_value = (0, "模拟")
                result = agent.desktop({"mode": mode, "target": "模拟会话"})
                if not background and mode in ("lookup", "current"):
                    self.assertEqual(result[0], 3)
                    self.script.assert_not_called()
                    continue
                self.assertEqual(result, self.script.return_value)
                self.script.assert_called_once()
                script, payload = self.script.call_args.args
                passive = mode in ("probe", "inspect") or (background and mode != "open")
                self.assertEqual(script, agent.VISION_SCRIPT if passive else agent.DESKTOP_SCRIPT)
                self.assertEqual(bool(payload.get("background")), passive)
                self.assertFalse({"allowTray", "trayHandle", "trayPid"} & payload.keys())

    def test_old_ticket_is_a_single_unavailable_result(self):
        for mode, background, script in product(
                MODES, (True, False), (agent.VISION_SCRIPT, agent.DESKTOP_SCRIPT)):
            with self.subTest(mode=mode, background=background, script=script.name):
                self.script.reset_mock()
                self.script.return_value = (7, "TRAY 1234 5678")
                payload = {"mode": mode, "background": background}
                code, detail = agent.run_desktop_script(script, payload.copy())
                self.assertEqual(code, 2)
                self.assertNotIn("TRAY", detail)
                self.script.assert_called_once_with(script, payload)

    def test_background_jobs_never_fall_back_after_a_ticket(self):
        for mode in ("send", "inbox", "verify", "check", "lookup", "inspect"):
            with self.subTest(mode=mode):
                self.script.reset_mock()
                self.script.return_value = (7, "TRAY 1234 5678")
                self.assertEqual(agent.desktop({"mode": mode})[0], 2)
                self.script.assert_called_once_with(agent.VISION_SCRIPT,
                                                    {"mode": mode, "background": True})

    def test_ordinary_results_pass_through_without_retry(self):
        for mode, code in product(("send", "inbox", "verify", "inspect"), range(7)):
            with self.subTest(mode=mode, code=code):
                self.script.reset_mock()
                self.script.return_value = (code, "模拟结果")
                self.assertEqual(agent.desktop({"mode": mode}), self.script.return_value)
                self.script.assert_called_once_with(agent.VISION_SCRIPT,
                                                    {"mode": mode, "background": True})


if __name__ == "__main__":
    unittest.main()
