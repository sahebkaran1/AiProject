# -*- coding: utf-8 -*-
"""Tests for the assistant's skill tools in tools/editor.py.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import os
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_skills", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class SkillToolTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.addCleanup(setattr, editor, "SKILLS_DIR", editor.SKILLS_DIR)
        self.addCleanup(setattr, editor, "SKILLS_CONFIG_PATH", editor.SKILLS_CONFIG_PATH)
        editor.SKILLS_DIR = os.path.join(self.tmp, "skills")
        editor.SKILLS_CONFIG_PATH = os.path.join(self.tmp, "skills_config.json")
        self.cancel = threading.Event()

    def run_skill(self, **call):
        return editor.execute_skill_tool(call)

    def test_write_new_skill_enables_and_lists_it(self):
        ok, msg = self.run_skill(tool="write_skill", name="short-answer", content="کوتاه جواب بده.")
        self.assertTrue(ok, msg)
        self.assertIn("فعال", msg)
        path = os.path.join(editor.SKILLS_DIR, "short-answer.md")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "کوتاه جواب بده.")
        self.assertIn("short-answer", editor.load_enabled_skills())

        ok, listing = self.run_skill(tool="list_skills", query="کوتاه")
        self.assertTrue(ok)
        self.assertIn("short-answer [فعال]", listing)
        self.assertIn("کوتاه جواب بده.", listing)

        ok, missing = self.run_skill(tool="list_skills", query="نامربوط")
        self.assertTrue(ok)
        self.assertIn("پیدا نشد", missing)

    def test_write_existing_keeps_disabled_state_unless_set(self):
        self.run_skill(tool="write_skill", name="rule", content="نسخهٔ اول")
        ok, _ = self.run_skill(tool="set_skill_enabled", name="rule", enabled="false")
        self.assertTrue(ok)
        self.assertNotIn("rule", editor.load_enabled_skills())

        ok, msg = self.run_skill(tool="write_skill", name="rule.md", content="نسخهٔ دوم")
        self.assertTrue(ok, msg)
        self.assertIn("ویرایش شد", msg)
        self.assertIn("غیرفعال", msg)
        self.assertNotIn("rule", editor.load_enabled_skills())
        self.assertIn("نسخهٔ دوم", editor.read_skills()["rule"])

        ok, _ = self.run_skill(tool="write_skill", name="rule", content="نسخهٔ سوم", enabled=True)
        self.assertTrue(ok)
        self.assertIn("rule", editor.load_enabled_skills())

    def test_set_enabled_rejects_unknown_and_bad_values(self):
        ok, msg = self.run_skill(tool="set_skill_enabled", name="missing", enabled=True)
        self.assertFalse(ok)
        self.assertIn("پیدا نشد", msg)
        self.run_skill(tool="write_skill", name="rule", content="متن")
        ok, _ = self.run_skill(tool="set_skill_enabled", name="rule", enabled="maybe")
        self.assertFalse(ok)

    def test_invalid_names_and_empty_content_are_rejected(self):
        for name in ("", "../escape", "a/b", "a\\b", ".hidden", "bad:name"):
            ok, _ = self.run_skill(tool="write_skill", name=name, content="متن")
            self.assertFalse(ok, name)
        ok, _ = self.run_skill(tool="write_skill", name="empty", content="   ")
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "escape.md")))

    def test_new_skill_disabled_when_requested(self):
        ok, msg = self.run_skill(tool="write_skill", name="off", content="متن", enabled="false")
        self.assertTrue(ok, msg)
        self.assertNotIn("off", editor.load_enabled_skills())
        self.assertIn("off", editor.read_skills())


class SkillToolDispatchTests(unittest.TestCase):
    class FakeRoot:
        def after(self, delay, fn):
            fn()

    def make_app(self, allow):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.FakeRoot()
        app._web_data_seen = False
        app.work_dir = lambda: editor.BASE_DIR
        app.steps = []
        app.chats = []
        app.asked = []
        app.append_step = lambda text, state: app.steps.append((text, state))
        app.append_chat = lambda role, text: app.chats.append((role, text))

        def ask(tool, target, call, cancel):
            app.asked.append((tool, target))
            return allow

        app._ask_approval = ask
        return app

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, editor, "SKILLS_DIR", editor.SKILLS_DIR)
        self.addCleanup(setattr, editor, "SKILLS_CONFIG_PATH", editor.SKILLS_CONFIG_PATH)
        editor.SKILLS_DIR = os.path.join(tmp.name, "skills")
        editor.SKILLS_CONFIG_PATH = os.path.join(tmp.name, "skills_config.json")
        self.cancel = threading.Event()

    def test_list_skills_does_not_ask_approval(self):
        app = self.make_app(False)
        result = app._handle_tool({"tool": "list_skills", "query": ""}, self.cancel)
        self.assertEqual(app.asked, [])
        self.assertEqual(app.chats[0][0], "مهارت")
        self.assertIn("هیچ مهارتی", result)

    def test_write_skill_denied_does_nothing(self):
        app = self.make_app(False)
        result = app._handle_tool(
            {"tool": "write_skill", "name": "rule", "content": "متن"}, self.cancel
        )
        self.assertIn("اجازه نداد", result)
        self.assertEqual(app.asked, [("write_skill", "rule")])
        self.assertFalse(os.path.exists(os.path.join(editor.SKILLS_DIR, "rule.md")))

    def test_write_skill_approved_changes_skill(self):
        app = self.make_app(True)
        result = app._handle_tool(
            {"tool": "write_skill", "name": "rule", "content": "متن"}, self.cancel
        )
        self.assertIn("ساخته شد", result)
        self.assertEqual(app.chats[0][0], "مهارت")
        self.assertIn("rule", editor.read_skills())

    def test_write_skill_works_outside_working_folder(self):
        app = self.make_app(True)
        app.work_dir = lambda: tempfile.gettempdir()
        result = app._handle_tool(
            {"tool": "write_skill", "name": "rule", "content": "متن"}, self.cancel
        )
        self.assertIn("ساخته شد", result)
        self.assertIn("rule", editor.read_skills())


if __name__ == "__main__":
    unittest.main()
