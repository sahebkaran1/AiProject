# -*- coding: utf-8 -*-
"""Tests for the file guard and path helpers in tools/editor.py.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()
BASE = editor.BASE_DIR


class AllowedPathTests(unittest.TestCase):
    def assertAllowed(self, path):
        self.assertIsNone(editor.tool_path_error(path, BASE), path)

    def test_relative_paths_inside_project(self):
        for rel in ("README.md", "tools/editor.py", "tools/skills/short-answer.md", "tools"):
            path = editor.resolve_tool_path(rel, BASE)
            self.assertTrue(os.path.isabs(path))
            self.assertAllowed(path)

    def test_absolute_path_inside_project(self):
        path = editor.resolve_tool_path(os.path.join(BASE, "tools", "editor.py"), BASE)
        self.assertAllowed(path)

    def test_dotdot_that_stays_inside_is_allowed(self):
        path = editor.resolve_tool_path("tools/../README.md", BASE)
        self.assertEqual(
            editor._real_path(path), editor._real_path(os.path.join(BASE, "README.md"))
        )
        self.assertAllowed(path)

    def test_is_inside_true_for_base_and_children(self):
        self.assertTrue(editor._is_inside(BASE, BASE))
        self.assertTrue(editor._is_inside(os.path.join(BASE, "tools", "editor.py"), BASE))

    def test_is_inside_false_for_similar_prefix_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(tmp, "ws")
            ws2 = os.path.join(tmp, "ws2")
            os.makedirs(ws)
            os.makedirs(ws2)
            other = os.path.join(ws2, "file.txt")
            self.assertTrue(editor._is_inside(ws, ws))
            self.assertFalse(editor._is_inside(other, ws))


class OutsidePathTests(unittest.TestCase):
    def assertOutsideBlocked(self, path):
        err = editor.tool_path_error(path, BASE)
        self.assertIsNotNone(err, path)
        self.assertIn("مجاز نیست", err)

    def test_parent_traversal_is_blocked(self):
        self.assertOutsideBlocked(editor.resolve_tool_path("../outside.txt", BASE))
        self.assertOutsideBlocked(editor.resolve_tool_path("tools/../../outside.txt", BASE))

    def test_absolute_path_outside_project_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = os.path.join(tmp, "file.txt")
            self.assertOutsideBlocked(editor.resolve_tool_path(outside, BASE))

    def test_drive_or_system_path_is_blocked(self):
        if os.name == "nt":
            self.assertOutsideBlocked("C:/Windows/win.ini")

    def test_empty_path_is_rejected(self):
        self.assertIsNotNone(editor.tool_path_error("", BASE))
        self.assertIsNotNone(editor.tool_path_error(None, BASE))

    def test_execute_write_outside_project_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "should_not_exist.txt")
            ok, msg = editor.execute_file_tool(
                {"tool": "write_file", "path": target, "content": "x"}, BASE
            )
            self.assertFalse(ok)
            self.assertFalse(os.path.exists(target))

    def test_execute_read_outside_project_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "file.txt")
            with open(target, "w", encoding="utf-8") as f:
                f.write("PRIVATE_CONTENT_42")
            ok, msg = editor.execute_file_tool({"tool": "read_file", "path": target}, BASE)
            self.assertFalse(ok)
            self.assertNotIn("PRIVATE_CONTENT_42", msg)

    def test_symlink_pointing_outside_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = os.path.join(tmp, "ws")
            outside = os.path.join(tmp, "outside.txt")
            os.makedirs(ws)
            with open(outside, "w", encoding="utf-8") as f:
                f.write("PRIVATE_CONTENT_42")
            link = os.path.join(ws, "link.txt")
            try:
                os.symlink(outside, link)
            except (OSError, NotImplementedError):
                self.skipTest("symlink is not allowed on this system")
            self.assertFalse(editor._is_inside(link, ws))
            ok, msg = editor.execute_file_tool({"tool": "read_file", "path": "link.txt"}, ws)
            self.assertFalse(ok)
            self.assertNotIn("PRIVATE_CONTENT_42", msg)


class BlockedFileTests(unittest.TestCase):
    BLOCKED = (
        ("online_config.json", editor.CONFIG_PATH),
        ("chat_history.json", editor.HISTORY_PATH),
        ("skills_config.json", editor.SKILLS_CONFIG_PATH),
    )

    def test_blocked_paths_are_blocked_absolute_and_relative(self):
        for rel, full in self.BLOCKED:
            for path in (full, editor.resolve_tool_path("tools/" + rel, BASE)):
                err = editor.tool_path_error(path, BASE)
                self.assertIsNotNone(err, path)
                self.assertIn("تنظیمات و تاریخچه", err)

    def test_execute_tools_refuse_blocked_files(self):
        for rel, full in self.BLOCKED:
            calls = (
                {"tool": "read_file", "path": full},
                {"tool": "write_file", "path": full, "content": "x"},
                {"tool": "edit_file", "path": full, "old": "a", "new": "b"},
            )
            for call in calls:
                ok, msg = editor.execute_file_tool(call, BASE)
                self.assertFalse(ok, call)
                self.assertIn("تنظیمات و تاریخچه", msg)

    def test_backup_folder_is_blocked(self):
        with tempfile.TemporaryDirectory() as ws:
            for call in (
                {"tool": "read_file", "path": ".editor_backups/index.json"},
                {"tool": "write_file", "path": ".editor_backups/index.json", "content": "[]"},
                {"tool": "list_dir", "path": ".editor_backups"},
            ):
                ok, msg = editor.execute_file_tool(call, ws)
                self.assertFalse(ok, call)
                self.assertIn("پشتیبان", msg)
            self.assertFalse(os.path.exists(os.path.join(ws, ".editor_backups")))

    def test_real_config_file_is_not_changed(self):
        before = None
        if os.path.isfile(editor.CONFIG_PATH):
            with open(editor.CONFIG_PATH, "rb") as f:
                before = f.read()
        ok, _ = editor.execute_file_tool(
            {"tool": "write_file", "path": editor.CONFIG_PATH, "content": "changed"}, BASE
        )
        self.assertFalse(ok)
        if before is not None:
            with open(editor.CONFIG_PATH, "rb") as f:
                self.assertEqual(f.read(), before)


class AllowedToolExecutionTests(unittest.TestCase):
    def test_file_tools_work_inside_working_folder(self):
        with tempfile.TemporaryDirectory() as ws:
            ok, _ = editor.execute_file_tool({"tool": "make_dir", "path": "sub"}, ws)
            self.assertTrue(ok)
            ok, _ = editor.execute_file_tool(
                {"tool": "write_file", "path": "sub/a.txt", "content": "hello"}, ws
            )
            self.assertTrue(ok)
            ok, msg = editor.execute_file_tool({"tool": "read_file", "path": "sub/a.txt"}, ws)
            self.assertTrue(ok)
            self.assertIn("hello", msg)
            ok, _ = editor.execute_file_tool(
                {"tool": "edit_file", "path": "sub/a.txt", "old": "hello", "new": "bye"}, ws
            )
            self.assertTrue(ok)
            with open(os.path.join(ws, "sub", "a.txt"), encoding="utf-8") as f:
                self.assertEqual(f.read(), "bye")
            ok, msg = editor.execute_file_tool({"tool": "list_dir", "path": "sub"}, ws)
            self.assertTrue(ok)
            self.assertIn("a.txt", msg)

    def test_unknown_tool_still_rejected(self):
        with tempfile.TemporaryDirectory() as ws:
            ok, _ = editor.execute_file_tool({"tool": "delete_file", "path": "x"}, ws)
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
