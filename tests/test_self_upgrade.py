# -*- coding: utf-8 -*-
"""Tests for self-upgrade safety: git checkpoint, validation, and rollback."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_upgrade", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


def run_git(cwd, *args):
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    proc = subprocess.run(
        ["git"] + list(args),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if proc.returncode != 0:
        raise AssertionError("git %s failed: %s%s" % (args, proc.stdout, proc.stderr))
    return proc.stdout.strip()


def write_text(path, text):
    parent = os.path.dirname(path)
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class FakeVar:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class ImmediateRoot:
    def after(self, delay, fn):
        fn()


PASSING_TEST = """# -*- coding: utf-8 -*-
import unittest

class SampleTests(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(1, 1)
"""

FAILING_TEST = """# -*- coding: utf-8 -*-
import unittest

class SampleTests(unittest.TestCase):
    def test_boom(self):
        self.fail("boom-details")
"""


class GitCheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.tools = os.path.join(self.root, "tools")
        os.makedirs(self.tools)
        write_text(os.path.join(self.tools, "editor.py"), "version A\n")
        write_text(os.path.join(self.tools, "helper.py"), "helper A\n")
        run_git(self.root, "init", "-q")
        run_git(self.root, "config", "user.email", "test@example.com")
        run_git(self.root, "config", "user.name", "Test User")
        run_git(self.root, "add", "-A")
        run_git(self.root, "commit", "-q", "-m", "initial")

    def test_checkpoint_commits_previous_version_of_app_folder_only(self):
        write_text(os.path.join(self.tools, "editor.py"), "version B\n")
        write_text(os.path.join(self.root, "notes.txt"), "unrelated\n")
        info = editor.commit_self_upgrade_checkpoint(self.tools, reason="editor.py")
        self.assertTrue(info["ok"], info["error"])
        self.assertTrue(info["committed"])
        self.assertEqual(info["app_rel"], "tools")
        self.assertEqual(info["checkpoint"], run_git(self.root, "rev-parse", "HEAD"))
        self.assertEqual(
            run_git(self.root, "show", "HEAD:tools/editor.py"), "version B"
        )
        self.assertEqual(run_git(self.root, "status", "--porcelain", "--", "tools"), "")
        self.assertIn("notes.txt", run_git(self.root, "status", "--porcelain"))

    def test_checkpoint_without_changes_keeps_head(self):
        head = run_git(self.root, "rev-parse", "HEAD")
        info = editor.commit_self_upgrade_checkpoint(self.tools)
        self.assertTrue(info["ok"], info["error"])
        self.assertFalse(info["committed"])
        self.assertEqual(info["checkpoint"], head)
        self.assertEqual(run_git(self.root, "rev-parse", "HEAD"), head)

    def test_rollback_restores_modified_deleted_and_removes_new_files(self):
        write_text(os.path.join(self.tools, "editor.py"), "version B\n")
        info = editor.commit_self_upgrade_checkpoint(self.tools)
        self.assertTrue(info["ok"], info["error"])
        # Simulate a self-upgrade: edit, delete, and create files inside tools/.
        write_text(os.path.join(self.tools, "editor.py"), "broken B\n")
        os.remove(os.path.join(self.tools, "helper.py"))
        write_text(os.path.join(self.tools, "new_module.py"), "new\n")
        write_text(os.path.join(self.root, "notes.txt"), "untouched\n")

        ok, msg = editor.rollback_self_upgrade(
            info["checkpoint"], info["repo_root"], info["app_rel"]
        )
        self.assertTrue(ok, msg)
        self.assertEqual(read_text(os.path.join(self.tools, "editor.py")), "version B\n")
        self.assertEqual(read_text(os.path.join(self.tools, "helper.py")), "helper A\n")
        self.assertFalse(os.path.exists(os.path.join(self.tools, "new_module.py")))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "notes.txt")))

    def test_checkpoint_fails_outside_git_repository(self):
        with tempfile.TemporaryDirectory() as plain:
            tools = os.path.join(plain, "tools")
            os.makedirs(tools)
            info = editor.commit_self_upgrade_checkpoint(tools)
            self.assertFalse(info["ok"])
            self.assertTrue(info["error"])


class ValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.tools = os.path.join(self.root, "tools")
        os.makedirs(self.tools)
        write_text(os.path.join(self.tools, "editor.py"), "x = 1\n")

    def test_passing_tests_return_ok(self):
        write_text(os.path.join(self.root, "tests", "test_ok.py"), PASSING_TEST)
        ok, detail = editor.run_self_upgrade_validation(
            self.root, self.tools, timeout=60
        )
        self.assertTrue(ok, detail)
        self.assertIn("موفق", detail)

    def test_failing_tests_return_error_with_output(self):
        write_text(os.path.join(self.root, "tests", "test_fail.py"), FAILING_TEST)
        ok, detail = editor.run_self_upgrade_validation(
            self.root, self.tools, timeout=60
        )
        self.assertFalse(ok)
        self.assertIn("boom-details", detail)

    def test_syntax_error_is_caught_before_tests(self):
        write_text(os.path.join(self.tools, "broken.py"), "def broken(:\n")
        write_text(os.path.join(self.root, "tests", "test_ok.py"), PASSING_TEST)
        ok, detail = editor.run_self_upgrade_validation(
            self.root, self.tools, timeout=60
        )
        self.assertFalse(ok)
        self.assertIn("نحوی", detail)

    def test_compile_only_when_no_tests_exist(self):
        ok, detail = editor.run_self_upgrade_validation(
            self.root, self.tools, timeout=60
        )
        self.assertTrue(ok, detail)
        self.assertIn("تستی", detail)


class BackupDiscardTests(unittest.TestCase):
    def test_discard_backups_since_removes_only_newer_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = tmp
            editor.execute_file_tool(
                {"tool": "write_file", "path": "a.txt", "content": "a"}, ws
            )
            keep = len(editor._load_backup_index(ws))
            write_text(os.path.join(ws, "b.txt"), "b0")
            editor.execute_file_tool(
                {"tool": "write_file", "path": "b.txt", "content": "b1"}, ws
            )
            editor.execute_file_tool(
                {"tool": "write_file", "path": "b.txt", "content": "b2"}, ws
            )
            entries = editor._load_backup_index(ws)
            self.assertEqual(len(entries), keep + 2)
            backup_files = [
                os.path.join(editor._backup_root(ws), entries[-1]["backup"]),
                os.path.join(editor._backup_root(ws), entries[-2]["backup"]),
            ]
            self.assertTrue(all(os.path.isfile(p) for p in backup_files))

            editor.discard_backups_since(ws, keep)
            remaining = editor._load_backup_index(ws)
            self.assertEqual(len(remaining), keep)
            self.assertFalse(any(os.path.isfile(p) for p in backup_files))


class SelfUpgradeAppTests(unittest.TestCase):
    class Root:
        def after(self, delay, fn):
            fn()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = os.path.realpath(tmp.name)
        self.tools = os.path.join(self.ws, "tools")
        os.makedirs(self.tools)
        self.source = os.path.join(self.tools, "editor.py")
        write_text(self.source, "version A\n")
        self._init_repo()

        self._old_app_dir = editor.APP_DIR
        self._old_base_dir = editor.BASE_DIR
        editor.APP_DIR = self.tools
        editor.BASE_DIR = self.ws
        self.addCleanup(self._restore_dirs)

        self.validation_calls = []
        self._old_validate = editor.run_self_upgrade_validation
        editor.run_self_upgrade_validation = self._fake_validate
        self.addCleanup(
            lambda: setattr(editor, "run_self_upgrade_validation", self._old_validate)
        )
        self.validation_result = (True, "تست‌ها موفق")

        self.app = self._make_app()

    def _restore_dirs(self):
        editor.APP_DIR = self._old_app_dir
        editor.BASE_DIR = self._old_base_dir

    def _fake_validate(self, base_dir=None, app_dir=None, timeout=None):
        self.validation_calls.append((base_dir, app_dir))
        return self.validation_result

    def _init_repo(self):
        run_git(self.ws, "init", "-q")
        run_git(self.ws, "config", "user.email", "test@example.com")
        run_git(self.ws, "config", "user.name", "Test User")
        run_git(self.ws, "add", "-A")
        run_git(self.ws, "commit", "-q", "-m", "initial")

    def _make_app(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.Root()
        app._self_upgrade = None
        app._web_data_seen = False
        app.file_access_var = FakeVar(True)
        app.web_access_var = FakeVar(False)
        app.internet_var = FakeVar(True)
        app.work_dir = lambda: self.ws
        app.chats = []
        app.steps = []
        app.append_chat = lambda role, text: app.chats.append((role, text))
        app.append_step = lambda text, status: app.steps.append((text, status))
        app._set_activity = lambda *a, **k: None
        app._show_tool_activity = lambda *a, **k: None
        app._add_history = lambda *a, **k: None
        app._ask_approval = lambda *a, **k: True
        app._ensure_access = lambda *a, **k: True
        return app

    def _edit(self, old, new, path=None):
        return self.app._handle_tool(
            {
                "tool": "edit_file",
                "path": path or self.source,
                "old": old,
                "new": new,
            },
            threading.Event(),
        )

    def _write_new(self, rel, content):
        return self.app._handle_tool(
            {"tool": "write_file", "path": os.path.join(self.tools, rel), "content": content},
            threading.Event(),
        )

    def _head_file(self, rel):
        return run_git(self.ws, "show", "HEAD:%s" % rel)

    def test_successful_self_edit_commits_previous_then_keeps_validated_change(self):
        # Simulate an uncommitted previous version that must be committed first.
        write_text(self.source, "version A2\n")
        head_before = run_git(self.ws, "rev-parse", "HEAD")
        result = self._edit("version A2", "version B")
        self.assertTrue(result.startswith("فایل ویرایش شد"), result)
        self.assertEqual(read_text(self.source), "version B\n")

        # Previous version (A2) was committed before the working tree changed.
        new_head = run_git(self.ws, "rev-parse", "HEAD")
        self.assertNotEqual(new_head, head_before)
        self.assertEqual(self._head_file("tools/editor.py"), "version A2")
        session = self.app._self_upgrade
        self.assertIsNotNone(session)
        self.assertEqual(session["checkpoint"], new_head)
        self.assertEqual(session["files"], [self.source])

        self.app._finalize_self_upgrade(threading.Event())
        self.assertIsNone(self.app._self_upgrade)
        self.assertEqual(read_text(self.source), "version B\n")
        self.assertEqual(self.validation_calls, [(self.ws, self.tools)])
        texts = "\n".join(text for _, text in self.app.chats)
        self.assertIn("خودارتقایی انجام شد", texts)
        self.assertIn("راه‌اندازی مجدد", texts)
        self.assertTrue(any(status == "done" for _, status in self.app.steps))

    def test_failed_validation_rolls_back_all_self_edits_and_backups(self):
        self._edit("version A", "version B")
        new_file = os.path.join(self.tools, "new_module.py")
        self._write_new("new_module.py", "new module\n")
        self.assertTrue(os.path.isfile(new_file))
        # Two successful writes made two backup entries in the working folder.
        self.assertEqual(len(editor._load_backup_index(self.ws)), 2)

        self.validation_result = (False, "تست‌ها خراب شد: AssertionError")
        self.app._finalize_self_upgrade(threading.Event())

        self.assertIsNone(self.app._self_upgrade)
        self.assertEqual(read_text(self.source), "version A\n")
        self.assertFalse(os.path.exists(new_file))
        self.assertEqual(self._head_file("tools/editor.py"), "version A")
        self.assertEqual(editor._load_backup_index(self.ws), [])
        texts = "\n".join(text for _, text in self.app.chats)
        self.assertIn("خودارتقایی ناموفق بود", texts)
        self.assertIn("AssertionError", texts)
        self.assertIn("برگشت", texts)
        self.assertTrue(
            any("ناموفق" in text and status in ("done", "error") for text, status in self.app.steps)
        )

    def test_cancelled_task_rolls_back_self_edit(self):
        self._edit("version A", "version B")
        cancel = threading.Event()
        cancel.set()
        self.app._finalize_self_upgrade(cancel)
        self.assertEqual(read_text(self.source), "version A\n")
        self.assertEqual(self.validation_calls, [])
        self.assertIsNone(self.app._self_upgrade)
        texts = "\n".join(text for _, text in self.app.chats)
        self.assertIn("لغو شد", texts)
        self.assertIn("برگشت", texts)

    def test_unexpected_abort_rolls_back_self_edit(self):
        self._edit("version A", "version B")
        self.app._abort_self_upgrade("خطای تست")
        self.assertEqual(read_text(self.source), "version A\n")
        self.assertIsNone(self.app._self_upgrade)
        texts = "\n".join(text for _, text in self.app.chats)
        self.assertIn("ناتمام", texts)
        self.assertIn("برگشت", texts)

    def test_edit_is_refused_when_checkpoint_commit_fails(self):
        old_commit = editor.commit_self_upgrade_checkpoint
        editor.commit_self_upgrade_checkpoint = lambda *a, **k: {
            "ok": False,
            "error": "git unavailable",
        }
        self.addCleanup(
            lambda: setattr(editor, "commit_self_upgrade_checkpoint", old_commit)
        )
        result = self._edit("version A", "version B")
        self.assertTrue(result.startswith("[خطا"), result)
        self.assertIn("هیچ تغییری", result)
        self.assertEqual(read_text(self.source), "version A\n")
        self.assertIsNone(self.app._self_upgrade)
        self.app._finalize_self_upgrade(threading.Event())
        self.assertEqual(self.validation_calls, [])

    def test_approval_denied_never_commits_or_edits(self):
        self.app._ask_approval = lambda *a, **k: False
        head = run_git(self.ws, "rev-parse", "HEAD")
        result = self._edit("version A", "version B")
        self.assertTrue(result.startswith("[خطا"), result)
        self.assertEqual(run_git(self.ws, "rev-parse", "HEAD"), head)
        self.assertEqual(read_text(self.source), "version A\n")
        self.assertIsNone(self.app._self_upgrade)

    def test_edit_of_ordinary_project_file_is_not_a_self_upgrade(self):
        note = os.path.join(self.ws, "note.txt")
        head = run_git(self.ws, "rev-parse", "HEAD")
        result = self.app._handle_tool(
            {"tool": "write_file", "path": note, "content": "hello"},
            threading.Event(),
        )
        self.assertTrue(result.startswith("فایل نوشته شد"), result)
        self.assertIsNone(self.app._self_upgrade)
        self.assertEqual(run_git(self.ws, "rev-parse", "HEAD"), head)
        self.assertEqual(self.validation_calls, [])

    def test_failed_edit_without_changes_does_not_run_validation(self):
        result = self._edit("missing text", "version B")
        self.assertTrue(result.startswith("[خطا"), result)
        self.assertIsNotNone(self.app._self_upgrade)
        self.assertEqual(self.app._self_upgrade["files"], [])
        self.app._finalize_self_upgrade(threading.Event())
        self.assertIsNone(self.app._self_upgrade)
        self.assertEqual(self.validation_calls, [])
        self.assertEqual(read_text(self.source), "version A\n")

    def test_self_edit_approval_explains_commit_and_rollback(self):
        # Use the real approval method instead of the always-yes stub.
        del self.app._ask_approval
        asked = []
        old_ask = editor.messagebox.askyesno
        editor.messagebox.askyesno = lambda title, text, **k: asked.append((title, text)) or True
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old_ask))
        call = {"tool": "edit_file", "path": self.source, "old": "a", "new": "b"}
        self.assertTrue(
            self.app._ask_approval("edit_file", self.source, call, threading.Event())
        )
        self.assertEqual(len(asked), 1)
        self.assertIn("کامیت", asked[0][1])
        self.assertIn("به‌طور خودکار", asked[0][1])


class ChatStyleTests(unittest.TestCase):
    def test_assistant_role_is_not_overridden_by_tool_style(self):
        style = editor.CHAT_ROLE_STYLES["مدل"]
        self.assertEqual(style[0], "دستیار")
        self.assertEqual(style[4], "model")
        self.assertIn("سیستم", editor.CHAT_ROLE_STYLES)
        self.assertNotEqual(editor.CHAT_DEFAULT_STYLE[0], style[0])


if __name__ == "__main__":
    unittest.main()
