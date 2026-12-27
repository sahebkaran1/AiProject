# -*- coding: utf-8 -*-
"""Tests for separate conversations with their own working folder in tools/editor.py.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_conversations", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


def _restore_env(name, value):
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


class ConversationStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = tmp.name
        self.path = os.path.join(self.ws, "conversations.json")

    def test_missing_file_makes_one_conversation_for_base_folder(self):
        old_load = editor.load_history
        editor.load_history = lambda: []
        self.addCleanup(lambda: setattr(editor, "load_history", old_load))
        data = editor.load_conversations(self.path)
        self.assertEqual(len(data["conversations"]), 1)
        conv = data["conversations"][0]
        self.assertEqual(conv["id"], "main")
        self.assertEqual(data["active_id"], "main")
        self.assertEqual(conv["folder"], os.path.abspath(editor.BASE_DIR))
        self.assertEqual(conv["history"], [])

    def test_legacy_history_is_migrated(self):
        old_load = editor.load_history
        editor.load_history = lambda: [
            {"role": "user", "content": "سلام"},
            {"role": "assistant", "content": "سلام!"},
        ]
        self.addCleanup(lambda: setattr(editor, "load_history", old_load))
        data = editor.load_conversations(self.path)
        conv = data["conversations"][0]
        self.assertEqual(len(conv["history"]), 2)
        self.assertEqual(conv["history"][0]["content"], "سلام")

    def test_save_and_load_two_project_conversations(self):
        folder_a = os.path.join(self.ws, "project_a")
        folder_b = os.path.join(self.ws, "project_b")
        os.makedirs(folder_a)
        os.makedirs(folder_b)
        data = {
            "active_id": "p2",
            "conversations": [
                editor.new_conversation(folder=folder_a, history=[{"role": "user", "content": "کار A"}], conv_id="p1"),
                editor.new_conversation(folder=folder_b, conv_id="p2"),
            ],
        }
        self.assertTrue(editor.save_conversations(data, self.path))
        loaded = editor.load_conversations(self.path)
        self.assertEqual(loaded["active_id"], "p2")
        self.assertEqual([c["id"] for c in loaded["conversations"]], ["p1", "p2"])
        self.assertEqual(loaded["conversations"][0]["folder"], os.path.abspath(folder_a))
        self.assertEqual(loaded["conversations"][1]["folder"], os.path.abspath(folder_b))
        self.assertEqual(loaded["conversations"][0]["history"][0]["content"], "کار A")
        self.assertIn("project_a", loaded["conversations"][0]["title"])
        self.assertIn("project_b", loaded["conversations"][1]["title"])

    def test_clean_drops_bad_and_duplicate_items(self):
        data = editor.clean_conversations(
            {
                "active_id": "missing",
                "conversations": [
                    {"id": "a", "title": "  ", "folder": "", "history": "bad"},
                    {"id": "a", "title": "dup", "folder": ""},
                    "not a dict",
                    {"id": "", "title": "no id"},
                    {"id": "b", "title": "B", "folder": "", "history": [{"role": "user", "content": "x"}]},
                ],
            }
        )
        self.assertEqual([c["id"] for c in data["conversations"]], ["a", "b"])
        self.assertEqual(data["active_id"], "a")
        first = data["conversations"][0]
        self.assertEqual(first["title"], editor.DEFAULT_CONVERSATION_TITLE)
        self.assertEqual(first["folder"], os.path.abspath(editor.BASE_DIR))
        self.assertEqual(first["history"], [])
        self.assertEqual(len(data["conversations"][1]["history"]), 1)

    def test_titles(self):
        self.assertEqual(editor.title_from_text("  سلام   دنیا  "), "سلام دنیا")
        self.assertEqual(editor.title_from_text(""), editor.DEFAULT_CONVERSATION_TITLE)
        self.assertEqual(len(editor.title_from_text("x" * 100)), 40)
        self.assertIn("prj1", editor.title_from_folder(os.path.join(self.ws, "prj1")))
        self.assertEqual(editor.title_from_folder(""), editor.DEFAULT_CONVERSATION_TITLE)
        self.assertEqual(len(editor._clean_conversation_title("y" * 100)), 60)

    def test_conversations_file_is_blocked_for_tools(self):
        err = editor.tool_path_error(editor.CONVERSATIONS_PATH, editor.BASE_DIR)
        self.assertIsNotNone(err)
        self.assertIn("تنظیمات و تاریخچه", err)

    def test_file_is_valid_json_lines_after_save(self):
        data = editor.load_conversations(self.path)
        editor.save_conversations(data, self.path)
        with open(self.path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.assertIn("conversations", raw)
        self.assertIn("active_id", raw)


class ConversationAppTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = tmp.name
        self.folder_a = os.path.join(self.ws, "proj_a")
        self.folder_b = os.path.join(self.ws, "proj_b")
        os.makedirs(self.folder_a)
        os.makedirs(self.folder_b)
        self.old_base = editor.BASE_DIR
        self.old_conv_path = editor.CONVERSATIONS_PATH
        editor.BASE_DIR = self.folder_a
        editor.CONVERSATIONS_PATH = os.path.join(self.ws, "conversations.json")
        self.addCleanup(self.restore)

    def restore(self):
        editor.BASE_DIR = self.old_base
        editor.CONVERSATIONS_PATH = self.old_conv_path

    def make_app(self):
        class FakeRoot:
            def after(self, delay, fn):
                fn()

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = FakeRoot()
        app.busy = False
        app.append_step = lambda *a, **k: None
        app.append_chat = lambda *a, **k: None
        app._ask_approval = lambda *a, **k: True
        app.clear_steps = lambda: None
        app.conversations = {
            "active_id": "b",
            "conversations": [
                {
                    "id": "a", "title": "پروژه: proj_a", "folder": self.folder_a,
                    "history": [{"role": "user", "content": "کار A"}], "created": "",
                },
                {
                    "id": "b", "title": "پروژه: proj_b", "folder": self.folder_b,
                    "history": [], "created": "",
                },
            ],
        }
        app.history = app.conversations["conversations"][1]["history"]
        return app

    def test_work_dir_uses_active_conversation_folder(self):
        app = self.make_app()
        self.assertEqual(app.work_dir(), os.path.abspath(self.folder_b))
        app.conversations["active_id"] = "a"
        self.assertEqual(app.work_dir(), os.path.abspath(self.folder_a))

    def test_work_dir_falls_back_to_base_when_folder_missing(self):
        app = self.make_app()
        app.conversations["conversations"][1]["folder"] = os.path.join(self.ws, "gone")
        self.assertEqual(app.work_dir(), os.path.abspath(editor.BASE_DIR))

    def test_write_tool_writes_inside_active_conversation_folder(self):
        app = self.make_app()
        result = app._handle_tool(
            {"tool": "write_file", "path": "note.txt", "content": "سلام"},
            threading.Event(),
        )
        self.assertNotIn("[خطا", result)
        self.assertTrue(os.path.isfile(os.path.join(self.folder_b, "note.txt")))
        self.assertFalse(os.path.isfile(os.path.join(self.folder_a, "note.txt")))

    def test_switching_conversation_changes_target_folder(self):
        app = self.make_app()
        app.conversations["active_id"] = "a"
        app.history = app.conversations["conversations"][0]["history"]
        result = app._handle_tool(
            {"tool": "write_file", "path": "note.txt", "content": "A"},
            threading.Event(),
        )
        self.assertNotIn("[خطا", result)
        self.assertTrue(os.path.isfile(os.path.join(self.folder_a, "note.txt")))
        self.assertFalse(os.path.isfile(os.path.join(self.folder_b, "note.txt")))

    def test_path_outside_conversation_folder_is_blocked(self):
        app = self.make_app()
        other = os.path.join(self.folder_a, "secret.txt")
        ok, msg = editor.execute_file_tool(
            {"tool": "write_file", "path": other, "content": "x"}, app.work_dir()
        )
        self.assertFalse(ok)
        self.assertFalse(os.path.exists(other))

    def make_desktop_app(self):
        app = self.make_app()
        app._show_current_chat = lambda: None
        app._refresh_conversation_ui = lambda: None
        desktop = os.path.join(self.ws, "Desktop")
        os.makedirs(desktop, exist_ok=True)
        old = editor.desktop_dir
        editor.desktop_dir = lambda: os.path.abspath(desktop)
        self.addCleanup(lambda: setattr(editor, "desktop_dir", old))
        return app, desktop

    def test_desktop_button_opens_new_chat_with_desktop_folder(self):
        app, desktop = self.make_desktop_app()
        app.on_desktop_chat()
        self.assertEqual(app.work_dir(), os.path.abspath(desktop))
        active = app.conversations["active_id"]
        conv = [c for c in app.conversations["conversations"] if c["id"] == active][0]
        self.assertEqual(conv["folder"], os.path.abspath(desktop))
        self.assertIn("Desktop", conv["title"])
        self.assertEqual(app.history, [])
        saved = editor.load_conversations(editor.CONVERSATIONS_PATH)
        self.assertEqual(saved["active_id"], active)
        active_saved = [c for c in saved["conversations"] if c["id"] == active][0]
        self.assertEqual(active_saved["folder"], os.path.abspath(desktop))
        old_conv = [c for c in saved["conversations"] if c["id"] == "b"][0]
        self.assertEqual(len(old_conv["history"]), 0)

    def test_desktop_button_does_nothing_while_busy(self):
        app, _ = self.make_desktop_app()
        app.busy = True
        count = len(app.conversations["conversations"])
        app.on_desktop_chat()
        self.assertEqual(len(app.conversations["conversations"]), count)
        self.assertEqual(app.conversations["active_id"], "b")

    def test_desktop_button_warns_when_desktop_is_missing(self):
        app = self.make_app()
        old = editor.desktop_dir
        editor.desktop_dir = lambda: ""
        self.addCleanup(lambda: setattr(editor, "desktop_dir", old))
        old_warn = editor.messagebox.showwarning
        warnings = []
        editor.messagebox.showwarning = lambda *a, **k: warnings.append(a)
        self.addCleanup(lambda: setattr(editor.messagebox, "showwarning", old_warn))
        count = len(app.conversations["conversations"])
        app.on_desktop_chat()
        self.assertEqual(len(app.conversations["conversations"]), count)
        self.assertEqual(app.conversations["active_id"], "b")
        self.assertEqual(len(warnings), 1)

    def test_desktop_dir_returns_a_real_folder(self):
        path = editor.desktop_dir()
        if path:
            self.assertTrue(os.path.isdir(path))
            self.assertTrue(os.path.isabs(path))

    def test_desktop_dir_prefers_onedrive_desktop(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        desktop = os.path.join(tmp.name, "Desktop")
        os.makedirs(desktop)
        old_env = os.environ.get("OneDrive")
        old_profile = os.environ.get("USERPROFILE")
        os.environ["OneDrive"] = tmp.name
        os.environ["USERPROFILE"] = os.path.join(tmp.name, "profile")
        self.addCleanup(lambda: _restore_env("OneDrive", old_env))
        self.addCleanup(lambda: _restore_env("USERPROFILE", old_profile))
        self.assertEqual(editor.desktop_dir(), os.path.abspath(desktop))

    def test_working_folder_prompt_states_the_active_folder(self):
        app = self.make_app()
        prompt = app._working_folder_prompt()
        self.assertIn("پوشهٔ کاری فعلی: " + os.path.abspath(self.folder_b), prompt)
        self.assertIn("list_dir", prompt)
        app.conversations["active_id"] = "a"
        self.assertIn(os.path.abspath(self.folder_a), app._working_folder_prompt())

    def test_working_folder_prompt_uses_desktop_for_desktop_chat(self):
        app, desktop = self.make_desktop_app()
        app.on_desktop_chat()
        self.assertIn(
            "پوشهٔ کاری فعلی: " + os.path.abspath(desktop), app._working_folder_prompt()
        )

    def test_save_current_conversation_keeps_history_and_folder(self):
        app = self.make_app()
        app.history = [{"role": "user", "content": "پیام جدید"}]
        self.assertTrue(app._save_current_conversation())
        saved = editor.load_conversations(editor.CONVERSATIONS_PATH)
        active = saved["active_id"]
        self.assertEqual(active, "b")
        conv = [c for c in saved["conversations"] if c["id"] == active][0]
        self.assertEqual(conv["folder"], os.path.abspath(self.folder_b))
        self.assertEqual(conv["history"][0]["content"], "پیام جدید")


if __name__ == "__main__":
    unittest.main()
