# -*- coding: utf-8 -*-
"""Tests for backup and restore of file changes in tools/editor.py.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_backup", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class BackupRestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = tmp.name

    def read(self, rel):
        with open(os.path.join(self.ws, rel), encoding="utf-8") as f:
            return f.read()

    def write_original(self, rel, text):
        with open(os.path.join(self.ws, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def last_info(self):
        entries = editor._load_backup_index(self.ws)
        return entries[-1] if entries else None

    def test_write_new_file_backs_up_and_restore_deletes_it(self):
        ok, _ = editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "new"}, self.ws
        )
        self.assertTrue(ok)
        self.assertEqual(self.read("a.txt"), "new")
        info = self.last_info()
        self.assertIsNotNone(info)
        self.assertFalse(info["existed"])
        self.assertEqual(info["tool"], "write_file")

        ok, msg = editor.restore_last_change(self.ws)
        self.assertTrue(ok, msg)
        self.assertFalse(os.path.exists(os.path.join(self.ws, "a.txt")))
        self.assertIsNone(self.last_info())

        ok, _ = editor.restore_last_change(self.ws)
        self.assertFalse(ok)

    def test_overwrite_existing_file_restores_old_content(self):
        self.write_original("a.txt", "old content")
        ok, _ = editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "new content"}, self.ws
        )
        self.assertTrue(ok)
        self.assertEqual(self.read("a.txt"), "new content")
        info = self.last_info()
        self.assertTrue(info["existed"])
        self.assertTrue(info["backup"])

        ok, msg = editor.restore_last_change(self.ws)
        self.assertTrue(ok, msg)
        self.assertEqual(self.read("a.txt"), "old content")

    def test_edit_file_restores_old_content(self):
        self.write_original("a.txt", "hello world")
        ok, _ = editor.execute_file_tool(
            {"tool": "edit_file", "path": "a.txt", "old": "hello", "new": "bye"}, self.ws
        )
        self.assertTrue(ok)
        self.assertEqual(self.read("a.txt"), "bye world")
        self.assertEqual(self.last_info()["tool"], "edit_file")

        ok, msg = editor.restore_last_change(self.ws)
        self.assertTrue(ok, msg)
        self.assertEqual(self.read("a.txt"), "hello world")

    def test_failed_edit_creates_no_backup(self):
        self.write_original("a.txt", "hello")
        ok, _ = editor.execute_file_tool(
            {"tool": "edit_file", "path": "a.txt", "old": "missing", "new": "x"}, self.ws
        )
        self.assertFalse(ok)
        self.assertIsNone(self.last_info())
        self.assertEqual(self.read("a.txt"), "hello")

    def test_restore_walks_back_through_several_changes(self):
        editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "v1"}, self.ws
        )
        editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "v2"}, self.ws
        )
        editor.execute_file_tool(
            {"tool": "edit_file", "path": "a.txt", "old": "v2", "new": "v3"}, self.ws
        )
        self.assertEqual(self.read("a.txt"), "v3")

        self.assertTrue(editor.restore_last_change(self.ws)[0])
        self.assertEqual(self.read("a.txt"), "v2")
        self.assertTrue(editor.restore_last_change(self.ws)[0])
        self.assertEqual(self.read("a.txt"), "v1")
        self.assertTrue(editor.restore_last_change(self.ws)[0])
        self.assertFalse(os.path.exists(os.path.join(self.ws, "a.txt")))
        self.assertFalse(editor.restore_last_change(self.ws)[0])

    def test_backups_stay_inside_working_folder(self):
        self.write_original("a.txt", "old")
        editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "new"}, self.ws
        )
        root = editor._backup_root(self.ws)
        self.assertEqual(os.path.dirname(root), self.ws)
        self.assertTrue(os.path.isdir(root))
        info = self.last_info()
        self.assertTrue(os.path.isfile(os.path.join(root, info["backup"])))

    def forbid_entry(self, path):
        """Write a fake newest backup entry and return it."""
        root = editor._backup_root(self.ws)
        os.makedirs(root, exist_ok=True)
        entries = editor._load_backup_index(self.ws)
        entries.append({
            "time": "2026-01-01 00:00:00",
            "tool": "write_file",
            "path": path,
            "existed": True,
            "backup": "missing.bak",
        })
        with open(os.path.join(root, editor.BACKUP_INDEX_NAME), "w", encoding="utf-8") as f:
            json.dump(entries, f)
        return entries[-1]

    def test_restore_refuses_blocked_config_file(self):
        before = None
        if os.path.isfile(editor.CONFIG_PATH):
            with open(editor.CONFIG_PATH, "rb") as f:
                before = f.read()
        self.forbid_entry(editor.CONFIG_PATH)
        ok, msg = editor.restore_last_change(self.ws)
        self.assertFalse(ok)
        self.assertIn("تنظیمات و تاریخچه", msg)
        if before is not None:
            with open(editor.CONFIG_PATH, "rb") as f:
                self.assertEqual(f.read(), before)

    def test_restore_refuses_path_outside_project(self):
        with tempfile.TemporaryDirectory() as other:
            target = os.path.join(other, "outside.txt")
            with open(target, "w", encoding="utf-8") as f:
                f.write("keep")
            self.forbid_entry(target)
            ok, msg = editor.restore_last_change(self.ws)
            self.assertFalse(ok)
            self.assertIn("مجاز نیست", msg)
            with open(target, encoding="utf-8") as f:
                self.assertEqual(f.read(), "keep")

    def test_restore_refuses_unsafe_backup_name(self):
        self.write_original("a.txt", "old")
        editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "new"}, self.ws
        )
        entries = editor._load_backup_index(self.ws)
        entries[-1]["backup"] = "../outside.bak"
        editor._save_backup_index(self.ws, entries)
        ok, msg = editor.restore_last_change(self.ws)
        self.assertFalse(ok)
        self.assertIn("نامعتبر", msg)
        self.assertEqual(self.read("a.txt"), "new")

    def test_restore_fails_when_backup_file_is_missing(self):
        self.write_original("a.txt", "old")
        editor.execute_file_tool(
            {"tool": "write_file", "path": "a.txt", "content": "new"}, self.ws
        )
        info = self.last_info()
        os.remove(os.path.join(editor._backup_root(self.ws), info["backup"]))
        ok, msg = editor.restore_last_change(self.ws)
        self.assertFalse(ok)
        self.assertIn("پشتیبان پیدا نشد", msg)
        self.assertEqual(self.read("a.txt"), "new")
        self.assertIsNotNone(self.last_info())


if __name__ == "__main__":
    unittest.main()
