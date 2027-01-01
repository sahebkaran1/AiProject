# -*- coding: utf-8 -*-
"""Tests for in-chat ask_user questions: chat bubble, options, free-text answer.

These tests patch the Tk widget classes with small fakes so they run without a
display (for example in CI), while exercising the real UI flow in editor.py.
"""

import importlib.util
import os
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location(
        "editor_under_test_askui", EDITOR_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class FakeWidget:
    def __init__(self, master=None, **kw):
        self.master = master
        self.kw = dict(kw)
        self.packed = False
        self.destroyed = False

    def pack(self, *args, **kwargs):
        self.packed = True

    def pack_forget(self):
        pass

    def configure(self, **kwargs):
        self.kw.update(kwargs)

    config = configure

    def cget(self, key):
        return self.kw.get(key)

    def bind(self, *args, **kwargs):
        return None

    def destroy(self):
        self.destroyed = True


class FakeButton(FakeWidget):
    def invoke(self):
        if str(self.kw.get("state", "normal")) == "disabled":
            return None
        command = self.kw.get("command")
        if command is not None:
            return command()
        return None


class FakeInput:
    def __init__(self):
        self.text = ""
        self.kw = {}
        self.focused = False

    def get(self, start, end):
        return self.text

    def delete(self, start, end):
        self.text = ""

    def insert(self, index, text):
        self.text += text

    def cget(self, key):
        return self.kw.get(key, "normal")

    def configure(self, **kw):
        self.kw.update(kw)

    def focus_set(self):
        self.focused = True

    def mark_set(self, *args):
        pass

    def tag_ranges(self, tag):
        return ()


class FakeRoot:
    def __init__(self):
        self.destroyed = False

    def after(self, delay, fn):
        fn()

    def clipboard_get(self):
        raise editor.tk.TclError("no text")

    def destroy(self):
        self.destroyed = True

    def configure(self, **kw):
        pass


class AskUserChatBase(unittest.TestCase):
    def setUp(self):
        for name, cls in (
            ("Frame", FakeWidget),
            ("Button", FakeButton),
            ("Label", FakeWidget),
        ):
            patcher = mock.patch.object(editor.tk, name, cls)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.chats = []
        self.history = []
        self.fit_calls = []
        self.root = FakeRoot()

        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.root
        app.busy = False
        app.cancel_event = threading.Event()
        app._pending_question = None
        app.input_text = FakeInput()
        app.btn_send = FakeButton(text="ارسال")
        app._pending_image = None
        app._web_data_seen = False
        app.work_dir = lambda: editor.BASE_DIR
        app.append_chat = self.fake_append_chat
        app._fit_chat_bubble = lambda handle: self.fit_calls.append(handle)
        app._scroll_chat_to_end = lambda: None
        app._bind_chat_wheel = lambda widget: None
        app._update_image_button = lambda *a, **k: None
        app._keep_input_rtl = lambda: None
        app._add_history = lambda role, content: self.history.append((role, content))
        app.append_step = lambda *a, **k: None
        app._show_tool_activity = lambda *a, **k: None
        app._set_status = lambda *a, **k: None
        app._set_idle_status = lambda: None
        app._set_activity = lambda *a, **k: None
        app._refresh_queue_ui = lambda: None
        app._queue_next_index = lambda: None
        self.app = app

    def fake_append_chat(self, role, text):
        self.chats.append((role, text))
        return {
            "role": role,
            "text": text,
            "kind": "tool",
            "card": FakeWidget(),
            "bg": "#fffbeb",
            "body": FakeWidget(),
        }

    def wait_until(self, predicate, timeout=3.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if predicate():
                return True
            time.sleep(0.01)
        return False

    def start_question(self, question, options=None, cancel=None):
        if cancel is None:
            cancel = self.app.cancel_event
        result = {}

        def worker():
            result["answer"] = self.app._ask_user_question(question, cancel, options)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        shown = self.wait_until(
            lambda: self.app._pending_question_state() is not None
            and self.app._pending_question.get("handle") is not None
        )
        self.assertTrue(shown, "question bubble did not appear in the chat")
        return thread, result

    def join(self, thread, timeout=3.0):
        thread.join(timeout)
        self.assertFalse(thread.is_alive(), "question worker did not finish")


class QuestionBubbleTests(AskUserChatBase):
    def test_numbered_question_shows_bubble_buttons_and_free_text_option(self):
        thread, result = self.start_question(
            "چه تخصصی داری؟ 1. رایانه 2. آرایشگری 3. رانندگی 4. توضیح کاربر"
        )
        state = self.app._pending_question
        self.assertEqual(state["options"], ["رایانه", "آرایشگری", "رانندگی"])
        self.assertEqual(len(state["buttons"]), 3)
        for index, (button, option) in enumerate(
            state["buttons"], start=1
        ):
            self.assertIn("%d. %s" % (index, option), button.kw["text"])
            self.assertTrue(button.packed)
        self.assertEqual(state["buttons"][0][1], "رایانه")
        free_button = state["free_button"]
        self.assertIsNotNone(free_button)
        self.assertIn(
            "%d. %s" % (4, editor.FREE_TEXT_OPTION), free_button.kw["text"]
        )
        # The chat bubble shows the clean question, not the numbered list.
        self.assertEqual(self.chats[0], ("پرسش", "چه تخصصی داری؟"))
        self.assertEqual(self.chats[0][1].count("\n"), 0)
        # The send button turns into the answer button while waiting.
        self.assertEqual(self.app.btn_send.kw["text"], "ارسال پاسخ")
        self.assertTrue(self.app.input_text.focused)
        self.app._cancel_pending_question()
        self.join(thread)
        self.assertIsNone(result["answer"])

    def test_clicking_an_option_returns_it_and_continues_the_task(self):
        thread, result = self.start_question("کدام؟", ["اول", "دوم"])
        state = self.app._pending_question
        chosen = state["buttons"][1][0]
        self.assertEqual(chosen.invoke(), True)
        self.join(thread)
        self.assertEqual(result["answer"], "دوم")
        self.assertEqual(self.chats[-1], ("شما", "دوم"))
        self.assertIsNone(self.app._pending_question)
        self.assertEqual(self.app.btn_send.kw["text"], "ارسال")
        for button, _ in state["buttons"]:
            self.assertEqual(button.kw["state"], "disabled")
        self.assertEqual(state["buttons"][1][0].kw["bg"], editor.UI_ACCENT)
        self.assertEqual(state["buttons"][0][0].kw["bg"], "#ffffff")
        self.assertEqual(state["free_button"].kw["state"], "disabled")
        self.assertIn("پاسخ ثبت شد", state["hint_label"].kw["text"])
        # A second answer for the same question is ignored.
        self.assertFalse(self.app._answer_pending_question("دوباره"))
        self.assertEqual(self.chats[-1], ("شما", "دوم"))

    def test_free_text_option_focuses_input_and_typed_answer_continues(self):
        thread, result = self.start_question("کدام؟", ["اول", "دوم"])
        state = self.app._pending_question
        state["free_button"].invoke()
        # Clicking «توضیح کاربر» only focuses the input; it does not answer.
        self.assertIsNone(result.get("answer"))
        self.assertIs(self.app._pending_question, state)
        self.assertTrue(thread.is_alive())
        self.assertTrue(self.app.input_text.focused)
        self.assertIn("کادر پایین", state["hint_label"].kw["text"])

        self.app.input_text.text = "پاسخ دلخواه من"
        self.app.send_chat()
        self.join(thread)
        self.assertEqual(result["answer"], "پاسخ دلخواه من")
        self.assertEqual(self.app.input_text.text, "")
        self.assertEqual(self.chats[-1], ("شما", "پاسخ دلخواه من"))
        self.assertIsNone(self.app._pending_question)
        self.assertEqual(self.app.btn_send.kw["text"], "ارسال")
        # The typed answer resumes the waiting task, not a new queue item.
        self.assertFalse(self.app.busy)
        self.assertEqual(getattr(self.app, "_queue_items", []), [])

    def test_clicked_suggestion_answers_the_pending_question(self):
        thread, result = self.start_question("کدام؟", ["اول", "دوم"])
        self.assertTrue(self.app.submit_suggestion("دوم"))
        self.join(thread)
        self.assertEqual(result["answer"], "دوم")
        self.assertEqual(self.chats[-1], ("شما", "دوم"))
        self.assertFalse(self.app.busy)
        self.assertEqual(getattr(self.app, "_queue_items", []), [])

    def test_plain_question_without_options_has_only_the_input(self):
        thread, result = self.start_question("نام پروژه چیست؟")
        state = self.app._pending_question
        self.assertEqual(state["options"], [])
        self.assertEqual(state["buttons"], [])
        self.assertIsNone(state["free_button"])
        self.assertIn("کادر پایین", state["hint_label"].kw["text"])
        self.app.input_text.text = "پروژهٔ من"
        self.app.send_chat()
        self.join(thread)
        self.assertEqual(result["answer"], "پروژهٔ من")
        self.assertEqual(self.chats[-1], ("شما", "پروژهٔ من"))

    def test_explicit_options_hide_free_text_choice_and_number_it_last(self):
        thread, result = self.start_question(
            "کدام؟", ["اول", "دوم", "توضیح کاربر"]
        )
        state = self.app._pending_question
        self.assertEqual(state["options"], ["اول", "دوم"])
        self.assertEqual(len(state["buttons"]), 2)
        self.assertIn(
            "3. %s" % editor.FREE_TEXT_OPTION, state["free_button"].kw["text"]
        )
        self.assertEqual(self.app._answer_pending_question("اول"), True)
        self.join(thread)
        self.assertEqual(result["answer"], "اول")


class QuestionCancelTests(AskUserChatBase):
    def test_stop_button_cancels_the_waiting_question(self):
        app = self.app
        app.busy = True
        app._queue_items = []
        app._queue_current = None
        app._queue_abort = False
        app._pending_jump = None
        app._jump_target_id = None
        app._jump_remaining = 0
        with mock.patch.object(editor, "close_active_responses", lambda: None):
            thread, result = self.start_question("کدام؟", ["اول"])
            state = app._pending_question
            app.stop()
            self.join(thread)
        self.assertIsNone(result["answer"])
        self.assertTrue(app.cancel_event.is_set())
        self.assertTrue(state["cancelled"])
        self.assertIsNone(app._pending_question)
        self.assertIn("لغو شد", state["hint_label"].kw["text"])
        self.assertNotIn("شما", [role for role, _ in self.chats])
        for button, _ in state["buttons"]:
            self.assertEqual(button.kw["state"], "disabled")
        self.assertEqual(state["free_button"].kw["state"], "disabled")
        # The task is still stopping (busy), so the send button returns to the
        # queue label instead of the plain «ارسال».
        self.assertEqual(app.btn_send.kw["text"], "افزودن به صف")

    def test_cancel_event_cancels_the_question_and_returns_none(self):
        cancel = threading.Event()
        thread, result = self.start_question("کدام؟", ["اول"], cancel=cancel)
        state = self.app._pending_question
        cancel.set()
        self.join(thread)
        self.assertIsNone(result["answer"])
        self.assertTrue(state["cancelled"])
        self.assertIsNone(self.app._pending_question)
        self.assertIn("لغو شد", state["hint_label"].kw["text"])
        self.assertEqual(self.app.btn_send.kw["text"], "ارسال")

    def test_already_cancelled_task_does_not_show_the_question(self):
        cancel = threading.Event()
        cancel.set()
        answer = self.app._ask_user_question("کدام؟", cancel, ["اول"])
        self.assertIsNone(answer)
        self.assertEqual(self.chats, [])
        self.assertIsNone(getattr(self.app, "_pending_question", None))

    def test_closing_the_window_cancels_the_question(self):
        thread, result = self.start_question("کدام؟", ["اول"])
        state = self.app._pending_question
        self.app.on_close()
        self.join(thread)
        self.assertIsNone(result["answer"])
        self.assertTrue(state["cancelled"])
        self.assertTrue(self.root.destroyed)
        self.assertTrue(self.app.cancel_event.is_set())

    def test_finishing_the_task_cancels_a_leftover_question(self):
        app = self.app
        app.busy = True
        app._queue_items = []
        app._queue_current = None
        app._queue_abort = False
        app._apply_busy_ui = lambda busy: setattr(app, "busy", bool(busy))
        thread, result = self.start_question("کدام؟", ["اول"])
        state = app._pending_question
        app._finish_task()
        self.join(thread)
        self.assertIsNone(result["answer"])
        self.assertTrue(state["cancelled"])
        self.assertIsNone(app._pending_question)
        self.assertFalse(app.busy)


class AskUserToolChatTests(AskUserChatBase):
    def test_ask_user_tool_uses_the_chat_bubble_and_returns_the_clicked_option(self):
        app = self.app
        calls = []

        def worker():
            calls.append(
                app._handle_tool(
                    {
                        "tool": "ask_user",
                        "question": "کدام؟ 1. اول 2. دوم 3. توضیح کاربر",
                    },
                    threading.Event(),
                )
            )

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        shown = self.wait_until(
            lambda: app._pending_question is not None
            and app._pending_question.get("handle") is not None
        )
        self.assertTrue(shown, "question bubble did not appear in the chat")
        state = app._pending_question
        self.assertEqual(state["options"], ["اول", "دوم"])
        state["buttons"][1][0].invoke()
        thread.join(3.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(calls), 1)
        self.assertIn("پاسخ کاربر به سؤال «کدام؟»: دوم", calls[0])
        self.assertEqual(self.chats[0], ("پرسش", "کدام؟"))
        self.assertIn(("شما", "دوم"), self.chats)
        # The last bubble is the tool activity result, not a second question.
        self.assertEqual(self.chats[-1][0], "پرسش")
        self.assertIn("پاسخ کاربر", self.chats[-1][1])
        self.assertEqual(
            self.history,
            [
                ("assistant", "سؤال از کاربر: کدام؟ 1. اول 2. دوم 3. توضیح کاربر"),
                ("user", "دوم"),
            ],
        )

    def test_ask_user_tool_cancelled_by_stop_reports_cancelled(self):
        app = self.app
        app.busy = True
        app._queue_items = []
        app._queue_current = None
        app._queue_abort = False
        app._pending_jump = None
        app._jump_target_id = None
        app._jump_remaining = 0
        calls = []

        def worker():
            calls.append(
                app._handle_tool(
                    {"tool": "ask_user", "question": "کدام؟", "options": ["اول"]},
                    app.cancel_event,
                )
            )

        thread = threading.Thread(target=worker, daemon=True)
        with mock.patch.object(editor, "close_active_responses", lambda: None):
            thread.start()
            shown = self.wait_until(
                lambda: app._pending_question is not None
                and app._pending_question.get("handle") is not None
            )
            self.assertTrue(shown)
            app.stop()
            thread.join(3.0)
        self.assertFalse(thread.is_alive())
        self.assertTrue(calls and calls[0].startswith("[خطا"))
        self.assertIn("لغو شد", calls[0])
        # A cancelled question is not recorded as a Q&A in history.
        self.assertEqual(self.history, [])
        self.assertIsNone(app._pending_question)


class FolderOptionTests(AskUserChatBase):
    def test_folder_options_are_detected(self):
        for text in (
            "انتخاب پوشه",
            "انتخاب پوشهٔ MetaTrader 5",
            "باز کردن پوشه",
            "Choose folder",
            "Select Folder",
        ):
            self.assertTrue(editor.is_folder_picker_option(text), text)
        for text in (
            "بله",
            "خیر",
            "پوشه را دستی وارد می‌کنم",
            "توضیح کاربر",
            "رایانه",
        ):
            self.assertFalse(editor.is_folder_picker_option(text), text)

    def test_clicking_folder_option_opens_folder_dialog_and_returns_path(self):
        thread, result = self.start_question(
            "پوشهٔ MetaTrader 5 کجاست؟",
            ["انتخاب پوشه", "بعداً"],
        )
        state = self.app._pending_question
        picked = []

        def fake_askdirectory(**kwargs):
            picked.append(kwargs)
            return "C:/MT5"

        with mock.patch.object(
            editor.filedialog, "askdirectory", side_effect=fake_askdirectory
        ):
            self.assertTrue(state["buttons"][0][0].invoke())
        self.join(thread)
        self.assertEqual(len(picked), 1)
        self.assertEqual(result["answer"], "C:/MT5")
        self.assertEqual(self.chats[-1], ("شما", "C:/MT5"))
        self.assertIsNone(self.app._pending_question)

    def test_cancelled_folder_dialog_keeps_the_question_open(self):
        thread, result = self.start_question("کجاست؟", ["انتخاب پوشه"])
        state = self.app._pending_question
        with mock.patch.object(
            editor.filedialog, "askdirectory", return_value=""
        ):
            self.assertFalse(state["buttons"][0][0].invoke())
        self.assertIs(self.app._pending_question, state)
        self.assertTrue(thread.is_alive())
        self.app._cancel_pending_question()
        self.join(thread)
        self.assertIsNone(result["answer"])


if __name__ == "__main__":
    unittest.main()
