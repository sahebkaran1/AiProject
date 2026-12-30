# -*- coding: utf-8 -*-
"""Tests for the numbered command queue, jumps/loops, and standing access.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import os
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_queue", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class FakeVar:
    def __init__(self, value=False):
        self.value = bool(value)

    def get(self):
        return self.value

    def set(self, value):
        self.value = bool(value)


class FakeInput:
    def __init__(self):
        self.text = ""

    def get(self, start, end):
        return self.text

    def delete(self, start, end):
        self.text = ""

    def focus_set(self):
        return None


class FakeThread:
    started = []

    def __init__(self, target=None, args=(), daemon=None, **kwargs):
        self.target = target
        self.args = args
        self.daemon = daemon

    def start(self):
        FakeThread.started.append(self)


class JumpParserTests(unittest.TestCase):
    def test_persian_single_jump(self):
        self.assertEqual(editor.parse_jump_command("برو به فرمان ۴"), (4, 1))
        self.assertEqual(editor.parse_jump_command("برو به 4"), (4, 1))
        self.assertEqual(editor.parse_jump_command("پرش کن به فرمان 3"), (3, 1))

    def test_persian_repeat_loop(self):
        self.assertEqual(editor.parse_jump_command("۳ بار پرش کن به ۴"), (4, 3))
        self.assertEqual(editor.parse_jump_command("3بار برو به فرمان 4"), (4, 3))
        self.assertEqual(editor.parse_jump_command("فرمان 4 را 2 بار اجرا کن"), (4, 2))
        self.assertEqual(editor.parse_jump_command("سه بار برگرد به فرمان چهار"), (4, 3))

    def test_english_jump_and_loop(self):
        self.assertEqual(editor.parse_jump_command("goto 4"), (4, 1))
        self.assertEqual(editor.parse_jump_command("go to command 4"), (4, 1))
        self.assertEqual(editor.parse_jump_command("3 times jump to 4"), (4, 3))
        self.assertEqual(editor.parse_jump_command("jump to 4 3 times"), (4, 3))
        self.assertEqual(editor.parse_jump_command("loop 2 times from 2"), (2, 2))

    def test_rerun_from_step_phrase(self):
        self.assertEqual(editor.parse_jump_command("از مرحله ۲ دوباره اجرا کن"), (2, 1))
        self.assertEqual(editor.parse_jump_command("مرحله 2 را دوباره اجرا کن"), (2, 1))

    def test_normal_messages_are_not_jump_commands(self):
        self.assertIsNone(editor.parse_jump_command("سلام خوبی؟"))
        self.assertIsNone(editor.parse_jump_command("فایل را باز کن"))
        self.assertIsNone(editor.parse_jump_command("برو به فرمان"))
        self.assertIsNone(editor.parse_jump_command("0 بار پرش کن به 4"))


class QueueHarness(unittest.TestCase):
    def setUp(self):
        FakeThread.started = []
        self.launched = []
        self.history = []
        self.chats = []
        self.notes = []

        class FakeRoot:
            def after(self, delay, fn):
                fn()

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = FakeRoot()
        app.busy = False
        app.cancel_event = threading.Event()
        app.history = []
        app.input_text = FakeInput()
        app._queue_items = []
        app._queue_next_id = 1
        app._queue_current = None
        app._pending_jump = None
        app._jump_target_id = None
        app._jump_remaining = 0
        app._queue_abort = False
        app._resolve_task_backend = lambda: ("model", None)
        app._add_history = lambda role, content: None
        app.append_chat = lambda role, text: self.chats.append((role, text))
        app._apply_busy_ui = lambda busy: setattr(app, "busy", bool(busy))
        app._set_status = lambda *a, **k: None
        app._set_idle_status = lambda: None
        app._set_activity = lambda *a, **k: None
        app._refresh_queue_ui = lambda: None
        app._notify_queue = lambda text: self.notes.append(text)
        app._access_intent = lambda text: None
        app._keep_input_rtl = lambda: None
        app._sync_source_ui = lambda: None
        self.app = app

        patcher = mock.patch.object(editor.threading, "Thread", FakeThread)
        patcher.start()
        self.addCleanup(patcher.stop)

    def submit(self, text):
        self.app.input_text.text = text
        self.app.send_chat()

    def drain(self, limit=50):
        steps = 0
        while self.app.busy:
            steps += 1
            if steps > limit:
                self.fail("queue did not finish")
            self.app._finish_task()
        return steps

    def statuses(self):
        return [item["status"] for item in self.app._queue_items]

    def texts(self):
        return [item["text"] for item in self.app._queue_items]

    def launched_messages(self):
        # FakeThread args: (text, model, online, cancel, history, True, True)
        return [t.args[0] for t in FakeThread.started]


class CommandQueueTests(QueueHarness):
    def test_commands_sent_while_busy_are_queued_and_numbered(self):
        self.submit("A")
        self.assertTrue(self.app.busy)
        self.assertEqual(self.texts(), ["A"])
        self.assertEqual(self.statuses(), ["running"])

        self.submit("B")
        self.submit("C")
        self.assertEqual(self.texts(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["running", "pending", "pending"])
        self.assertEqual(self.app.input_text.text, "")

        steps = self.drain()
        self.assertEqual(steps, 3)
        self.assertEqual(self.launched_messages(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["done", "done", "done"])
        self.assertFalse(self.app.busy)

    def test_single_jump_skips_forward_to_target(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.submit("D")
        self.submit("برو به فرمان ۳")  # jump to command 3 (C)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "C", "D"])
        self.assertEqual(self.statuses(), ["done", "skipped", "done", "done"])

    def test_three_times_jump_to_four_repeats_target(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.submit("D")
        self.submit("۳ بار پرش کن به ۴")
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "D", "D", "D"])
        self.assertEqual(self.statuses(), ["done", "skipped", "skipped", "done"])

    def test_loop_from_earlier_command_repeats_segment(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.submit("D")
        self.submit("3 بار پرش کن به ۲")  # loop B, C, D three times
        self.drain()
        self.assertEqual(
            self.launched_messages(),
            ["A", "B", "C", "D", "B", "C", "D", "B", "C", "D"],
        )
        self.assertEqual(self.statuses(), ["done", "done", "done", "done"])

    def test_jump_to_missing_command_is_rejected(self):
        self.submit("A")
        self.submit("برو به فرمان 4")
        self.assertEqual(len(self.app._queue_items), 1)
        self.assertIsNone(self.app._pending_jump)
        self.assertTrue(any("در صف نیست" in n for n in self.notes))
        self.drain()
        self.assertEqual(self.launched_messages(), ["A"])

    def test_pending_items_can_be_edited_while_running(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.assertTrue(self.app._set_queue_item_text(1, "B edited"))
        self.assertEqual(self.texts(), ["A", "B edited", "C"])
        # Running and non-existing items cannot be edited; empty text is rejected.
        self.assertFalse(self.app._set_queue_item_text(0, "nope"))
        self.assertFalse(self.app._set_queue_item_text(5, "nope"))
        self.assertFalse(self.app._set_queue_item_text(2, "   "))
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B edited", "C"])

    def test_pending_items_can_be_deleted_but_running_one_cannot(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.assertFalse(self.app._delete_queue_item(0))
        self.assertTrue(self.app._delete_queue_item(1))  # delete B
        self.assertEqual(self.texts(), ["A", "C"])
        self.assertEqual(self.app._queue_current, 0)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "C"])

    def test_stop_pauses_queue_and_resume_continues_pending(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.app.cancel_event.set()
        self.app._queue_abort = True
        self.app._finish_task()
        self.assertFalse(self.app.busy)
        self.assertEqual(self.statuses(), ["stopped", "pending", "pending"])
        self.app.resume_queue()
        self.assertTrue(self.app.busy)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["stopped", "done", "done"])

    def test_idle_jump_restarts_completed_queue_from_target(self):
        self.submit("A")
        self.submit("B")
        self.drain()
        self.submit("برو به فرمان ۲")
        self.assertTrue(self.app.busy)
        self.assertEqual(self.launched_messages(), ["A", "B", "B"])
        self.drain()
        self.assertEqual(self.statuses(), ["done", "done"])

    def test_new_idle_message_starts_fresh_numbering(self):
        self.submit("A")
        self.submit("B")
        self.drain()
        self.submit("X")
        self.assertEqual(self.texts(), ["X"])
        self.drain()
        self.assertEqual(self.statuses(), ["done"])

    def test_text_edit_command_changes_pending_item(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.submit("فرمان ۲ را ویرایش کن به: B جدید")
        self.assertEqual(self.texts(), ["A", "B جدید", "C"])
        self.assertEqual(self.app.input_text.text, "")
        self.assertTrue(any("ویرایش شد" in n for n in self.notes))
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B جدید", "C"])

    def test_text_delete_command_removes_pending_item(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.submit("دستور ۲ را حذف کن")
        self.assertEqual(self.texts(), ["A", "C"])
        self.assertTrue(any("حذف شد" in n for n in self.notes))
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "C"])

    def test_text_edit_or_delete_of_running_item_is_rejected(self):
        self.submit("A")
        self.submit("B")
        self.submit("فرمان ۱ را حذف کن")
        self.assertEqual(self.texts(), ["A", "B"])
        self.assertTrue(any("فقط فرمان‌های در انتظار" in n for n in self.notes))
        self.submit("فرمان ۱ را ویرایش کن به: X")
        self.assertEqual(self.texts(), ["A", "B"])
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B"])

    def test_text_edit_or_delete_out_of_range_is_rejected(self):
        self.submit("A")
        self.submit("B")
        self.submit("فرمان ۹ را حذف کن")
        self.assertEqual(self.texts(), ["A", "B"])
        self.assertTrue(any("در صف نیست" in n for n in self.notes))
        self.drain()

    def test_continue_command_resumes_paused_queue(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.app.cancel_event.set()
        self.app._queue_abort = True
        self.app._finish_task()
        self.assertEqual(self.statuses(), ["stopped", "pending", "pending"])
        self.submit("ادامه بده")
        self.assertTrue(self.app.busy)
        self.assertEqual(self.app.input_text.text, "")
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["stopped", "done", "done"])

    def test_continue_command_reruns_last_finished_item_with_hint(self):
        self.submit("A")
        self.drain()
        self.submit("ادامه بده")
        self.assertTrue(self.app.busy)
        msgs = self.launched_messages()
        self.assertEqual(len(msgs), 2)
        self.assertTrue(msgs[1].startswith("A\n\n"))
        self.assertIn(editor.CONTINUE_HINT, msgs[1])
        self.assertEqual(self.texts(), ["A"])
        self.drain()

    def test_continue_without_queue_starts_new_run_with_hint(self):
        self.submit("ادامه بده")
        self.assertTrue(self.app.busy)
        self.assertIn(editor.CONTINUE_HINT, self.launched_messages()[0])
        self.assertEqual(self.texts(), ["ادامه بده"])
        self.drain()

    def test_queued_continue_message_gets_continue_hint(self):
        self.submit("A")
        self.submit("ادامه بده")
        self.drain()
        msgs = self.launched_messages()
        self.assertEqual(msgs[0], "A")
        self.assertTrue(msgs[1].startswith("ادامه بده\n\n"))
        self.assertIn(editor.CONTINUE_HINT, msgs[1])
        self.assertEqual(self.history_chats(), ["A", "ادامه بده"])

    def history_chats(self):
        return [t for r, t in self.chats if r == "شما"]

    def test_internet_request_denied_when_internet_off_idle(self):
        self.app.web_access_var = FakeVar(False)
        self.app.internet_var = FakeVar(False)
        self.submit("در اینترنت جستجو کن قیمت دلار")
        self.assertFalse(self.app.busy)
        self.assertEqual(FakeThread.started, [])
        self.assertEqual(self.app.input_text.text, "")
        reply = [t for r, t in self.chats if r == "مدل"]
        self.assertTrue(reply and reply[-1] == editor.INTERNET_DENIED_REPLY)
        self.assertIn("دسترسی اینترنت ندارم", reply[-1])

    def test_internet_request_reaches_backend_when_internet_on(self):
        self.app.web_access_var = FakeVar(True)
        self.app.internet_var = FakeVar(True)
        self.submit("در اینترنت جستجو کن قیمت دلار")
        self.assertTrue(self.app.busy)
        self.assertEqual(len(FakeThread.started), 1)
        self.assertEqual(FakeThread.started[0].args[6], True)
        self.drain()

    def test_queued_internet_request_gets_denial_when_off(self):
        self.submit("A")
        self.app.web_access_var = FakeVar(False)
        self.app.internet_var = FakeVar(False)
        self.submit("در اینترنت جستجو کن قیمت دلار")
        self.drain()
        self.assertEqual(self.launched_messages(), ["A"])
        self.assertEqual(self.statuses(), ["done", "done"])
        reply = [t for r, t in self.chats if r == "مدل"]
        self.assertEqual(reply[-1], editor.INTERNET_DENIED_REPLY)

    def test_launch_passes_actual_toggle_states_to_backend(self):
        self.app.file_access_var = FakeVar(False)
        self.app.web_access_var = FakeVar(True)
        self.app.internet_var = FakeVar(True)
        self.submit("سلام")
        worker = FakeThread.started[0]
        self.assertEqual(worker.args[5:7], (False, True))
        self.drain()


class EditAndHelperCommandTests(unittest.TestCase):
    def test_parse_delete_and_edit_commands(self):
        self.assertEqual(
            editor.parse_queue_edit_command("دستور ۵ را حذف کن"), ("delete", 5, None)
        )
        self.assertEqual(
            editor.parse_queue_edit_command("فرمان 2 را پاک کن"), ("delete", 2, None)
        )
        self.assertEqual(
            editor.parse_queue_edit_command("مرحله ۳ را ویرایش کن"), ("edit", 3, None)
        )
        self.assertEqual(
            editor.parse_queue_edit_command("فرمان ۲ را ویرایش کن به: متن تازه"),
            ("edit", 2, "متن تازه"),
        )
        self.assertEqual(
            editor.parse_queue_edit_command("command 4 edit: new text"),
            ("edit", 4, "new text"),
        )
        self.assertEqual(editor.parse_queue_edit_command("حذف 5"), ("delete", 5, None))

    def test_normal_messages_are_not_queue_edit_commands(self):
        for text in (
            "فایل ۵ را ویرایش کن",
            "سلام خوبی؟",
            "در اینترنت جستجو کن",
            "برو به فرمان ۴",
        ):
            self.assertIsNone(editor.parse_queue_edit_command(text), text)

    def test_is_continue_command(self):
        for text in ("ادامه بده", "ادامه", "لطفا ادامه بده", "continue", "Continue please!", "go on"):
            self.assertTrue(editor.is_continue_command(text), text)
        for text in ("ادامهٔ صف", "ادامه بده و فایل را باز کن", "سلام", ""):
            self.assertFalse(editor.is_continue_command(text), text)

    def test_requests_internet(self):
        for text in (
            "در اینترنت جستجو کن",
            "گوگل کن قیمت دلار",
            "این سایت را باز کن",
            "search the web for cats",
            "https://example.com را بخوان",
        ):
            self.assertTrue(editor.requests_internet(text), text)
        for text in ("سلام خوبی؟", "فایل a.txt را بخوان", "کد را ویرایش کن"):
            self.assertFalse(editor.requests_internet(text), text)

    def test_access_intent_ignores_plain_web_requests(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        for text in ("در اینترنت جستجو کن", "این سایت را باز کن", "دسترسی اینترنت فعال است؟"):
            intent = app._access_intent(text)
            if text.endswith("؟"):
                self.assertEqual(intent, ("status", None))
            else:
                self.assertIsNone(intent, text)
        self.assertEqual(app._access_intent("فعال کردن دسترسی وب"), ("internet", True))
        self.assertEqual(app._access_intent("غیرفعال کردن دسترسی فایل"), ("file", False))


class StandingPermissionTests(unittest.TestCase):
    def make_app(self, enabled):
        class Root:
            def after(self, delay, fn):
                fn()

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = Root()
        app.file_access_var = FakeVar(enabled)
        app.web_access_var = FakeVar(False)
        app._web_data_seen = False
        return app

    def test_approval_is_skipped_when_file_access_is_on(self):
        asked = []
        old = editor.messagebox.askyesno
        editor.messagebox.askyesno = lambda *a, **k: asked.append(a) or False
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old))
        app = self.make_app(True)
        call = {"tool": "write_file", "path": "a.txt", "content": "x"}
        self.assertTrue(app._ask_approval("write_file", "a.txt", call, threading.Event()))
        self.assertEqual(asked, [])

    def test_approval_still_asks_when_file_access_is_off(self):
        asked = []
        old = editor.messagebox.askyesno
        editor.messagebox.askyesno = lambda *a, **k: asked.append(a) or False
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old))
        app = self.make_app(False)
        call = {"tool": "write_file", "path": "a.txt", "content": "x"}
        self.assertFalse(app._ask_approval("write_file", "a.txt", call, threading.Event()))
        self.assertEqual(len(asked), 1)

    def test_ensure_access_grants_and_refreshes_toggle(self):
        events = []
        old = editor.messagebox.askyesno
        editor.messagebox.askyesno = lambda *a, **k: True
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old))
        app = self.make_app(False)
        app._on_toggle_file_access = lambda: events.append("file-on")
        app._on_toggle_web_access = lambda: events.append("web-on")
        self.assertTrue(app._ensure_access("file", threading.Event()))
        self.assertTrue(app.file_access_var.get())
        self.assertEqual(events, ["file-on"])
        # Now that access is on, a second call does not ask again.
        self.assertTrue(app._ensure_access("file", threading.Event()))
        self.assertEqual(events, ["file-on"])


class InternetToggleTests(unittest.TestCase):
    def make_app(self, online_ready):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.busy = False
        app.online_config = {"use_online": False, "providers": []}
        app.internet_var = FakeVar(False)
        app.web_access_var = FakeVar(False)
        app.online_var = FakeVar(False)
        app.file_access_var = FakeVar(False)
        app._online_config_complete = lambda: online_ready
        app._sync_source_ui = lambda: None
        app._refresh_access_status = lambda: None
        app._set_status = lambda *a, **k: None
        return app

    def patch_save(self):
        saved = []
        old = editor.save_online_config
        editor.save_online_config = lambda cfg: saved.append(dict(cfg)) or True
        self.addCleanup(lambda: setattr(editor, "save_online_config", old))
        return saved

    def test_internet_toggle_enables_web_and_online_when_configured(self):
        saved = self.patch_save()
        app = self.make_app(True)
        app._set_internet_permission(True)
        self.assertTrue(app.internet_var.get())
        self.assertTrue(app.web_access_var.get())
        self.assertTrue(app.online_var.get())
        self.assertTrue(app.online_config["use_online"])
        self.assertTrue(saved and saved[-1]["use_online"])
        app._set_internet_permission(False)
        self.assertFalse(app.internet_var.get())
        self.assertFalse(app.web_access_var.get())
        self.assertFalse(app.online_var.get())
        self.assertFalse(app.online_config["use_online"])
        self.assertFalse(saved[-1]["use_online"])

    def test_internet_toggle_without_online_settings_enables_web_only(self):
        self.patch_save()
        app = self.make_app(False)
        app._set_internet_permission(True)
        self.assertTrue(app.internet_var.get())
        self.assertTrue(app.web_access_var.get())
        self.assertFalse(app.online_var.get())
        self.assertFalse(app.online_config["use_online"])

    def test_toggle_internet_callback_uses_unified_permission(self):
        self.patch_save()
        app = self.make_app(True)
        chats = []
        app.append_chat = lambda role, text: chats.append((role, text))
        app.internet_var.set(True)
        app._on_toggle_internet()
        self.assertTrue(app.web_access_var.get())
        self.assertTrue(app.online_var.get())
        self.assertTrue(chats and chats[-1][0] == "اینترنت")


class WebDenialTests(unittest.TestCase):
    def make_app(self, internet_on):
        class Root:
            def after(self, delay, fn):
                fn()

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = Root()
        app.file_access_var = FakeVar(True)
        app.web_access_var = FakeVar(internet_on)
        app.internet_var = FakeVar(internet_on)
        app.append_step = lambda *a, **k: None
        app.append_chat = lambda *a, **k: None
        app._set_activity = lambda *a, **k: None
        app.work_dir = lambda: editor.BASE_DIR
        return app

    def test_web_tool_denied_without_prompt_when_internet_off(self):
        app = self.make_app(False)
        called = []
        asked = []
        old_exec = editor.execute_web_tool
        old_ask = editor.messagebox.askyesno
        editor.execute_web_tool = lambda *a, **k: called.append(a) or (True, "x")
        editor.messagebox.askyesno = lambda *a, **k: asked.append(a) or False
        self.addCleanup(lambda: setattr(editor, "execute_web_tool", old_exec))
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old_ask))
        result = app._handle_tool(
            {"tool": "search_web", "query": "تهران"}, threading.Event()
        )
        self.assertEqual(result, "[خطا: دسترسی اینترنت ندارم.]")
        self.assertEqual(called, [])
        self.assertEqual(asked, [])

    def test_web_tool_runs_when_internet_on(self):
        app = self.make_app(True)
        called = []
        old_exec = editor.execute_web_tool
        editor.execute_web_tool = lambda *a, **k: called.append(a) or (True, "نتیجه")
        self.addCleanup(lambda: setattr(editor, "execute_web_tool", old_exec))
        result = app._handle_tool(
            {"tool": "search_web", "query": "تهران"}, threading.Event()
        )
        self.assertEqual(result, "نتیجه")
        self.assertEqual(len(called), 1)


class DuplicateErrorTests(unittest.TestCase):
    def test_duplicate_error_chat_is_reported_only_once(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        self.assertFalse(
            app._is_duplicate_error_chat("وب", "[خطا: دسترسی اینترنت ندارم.]")
        )
        self.assertTrue(
            app._is_duplicate_error_chat("وب", "[خطا: دسترسی اینترنت ندارم.]")
        )
        self.assertFalse(app._is_duplicate_error_chat("وب", "[خطا: خطای دیگر]"))
        self.assertFalse(
            app._is_duplicate_error_chat("فایل", "[خطا: دسترسی اینترنت ندارم.]")
        )
        self.assertFalse(app._is_duplicate_error_chat("مدل", "[خطا: توضیح]"))
        self.assertFalse(app._is_duplicate_error_chat("مدل", "[خطا: توضیح]"))
        self.assertFalse(app._is_duplicate_error_chat("شما", "[خطا"))
        self.assertFalse(app._is_duplicate_error_chat("دستور", "خروجی عادی"))

    def test_duplicate_error_step_is_appended_once(self):
        class FakeText:
            def __init__(self):
                self.lines = []

            def configure(self, **kwargs):
                pass

            def insert(self, pos, text, tag=None):
                self.lines.append((pos, text, tag))

            def delete(self, *args):
                self.lines = []

            def see(self, pos):
                pass

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.steps_text = FakeText()
        app.append_step("خطا: جستجوی وب -> x", "error")
        app.append_step("خطا: جستجوی وب -> x", "error")
        app.append_step("انجام شد: جستجوی وب -> x", "done")
        app.append_step("خطا: جستجوی وب -> x", "error")
        self.assertEqual(len(app.steps_text.lines), 2)
        app.clear_steps()
        app.append_step("خطا: جستجوی وب -> x", "error")
        self.assertEqual(len(app.steps_text.lines), 1)


class SelfEditPathTests(unittest.TestCase):
    def test_app_source_is_allowed_from_another_working_folder(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
            source = os.path.join(editor.APP_DIR, "editor.py")
            self.assertIsNone(editor.tool_path_error(source, tmp))
            self.assertIsNone(
                editor.tool_path_error(
                    editor.resolve_tool_path("editor.py", editor.APP_DIR),
                    editor.APP_DIR,
                )
            )
            outside = os.path.join(other, "file.txt")
            self.assertIsNotNone(editor.tool_path_error(outside, tmp))
            self.assertIsNotNone(editor.tool_path_error(editor.CONFIG_PATH, tmp))
            self.assertIsNotNone(
                editor.tool_path_error(editor.HISTORY_PATH, editor.APP_DIR)
            )

    def test_working_folder_prompt_mentions_app_source_folder(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.work_dir = lambda: os.path.join(os.path.dirname(editor.APP_DIR), "somewhere")
        prompt = app._working_folder_prompt()
        self.assertIn(editor.APP_DIR, prompt)

    def test_system_prompts_allow_self_edit(self):
        self.assertIn("tools", editor.FILE_TOOL_SYSTEM)
        self.assertIn("tools", editor.NATIVE_TOOL_SYSTEM)


if __name__ == "__main__":
    unittest.main()
