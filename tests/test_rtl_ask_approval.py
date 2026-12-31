# -*- coding: utf-8 -*-
"""Tests for RTL display helpers, ask_user tool, and explicit self-edit/skill approvals."""

import importlib.util
import os
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_rtl", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class FakeVar:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class BidiHelperTests(unittest.TestCase):
    def test_detects_persian_and_ignores_latin(self):
        self.assertTrue(editor.has_rtl_text("سلام دنیا"))
        self.assertTrue(editor.has_rtl_text("path E:\\x را باز کن"))
        self.assertFalse(editor.has_rtl_text("E:\\aiproject\\tools\\editor.py"))
        self.assertFalse(editor.has_rtl_text(""))

    def test_rtl_line_gets_rlm_and_latin_line_does_not(self):
        text = "E:\\aiproject\\tools\\editor.py را باز کن\nprint('ok')\n\nسلام"
        lines = editor.bidi_lines(text)
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[0][1])
        self.assertTrue(lines[0][0].startswith(editor.RTL_MARK))
        self.assertFalse(lines[1][1])
        self.assertEqual(lines[1][0], "print('ok')")
        self.assertEqual(lines[2], ("", False))
        self.assertTrue(lines[3][1])
        self.assertEqual(lines[3][0], editor.RTL_MARK + "سلام")

    def test_bidi_display_normalizes_newlines_and_existing_marks(self):
        raw = "\u200fسلام\r\nok\rline2"
        out = editor.bidi_display(raw)
        self.assertEqual(
            out.split("\n"),
            [editor.RTL_MARK + "سلام", "ok", "line2"],
        )

    def test_strip_bidi_marks_keeps_zwnj_and_text(self):
        marked = editor.RTL_MARK + "می\u200cخواهم " + editor.RTL_MARK + "E:\\a"
        self.assertEqual(editor.strip_bidi_marks(marked), "می\u200cخواهم E:\\a")
        self.assertEqual(
            editor.strip_bidi_marks("a\u200eb\u202bc\u202cd\u2066e\u2069f"),
            "abcdef",
        )


class AskUserParsingTests(unittest.TestCase):
    def test_ask_user_block_is_parsed(self):
        calls = editor.parse_tool_calls(
            '[[FILE_TOOL]]{"tool": "ask_user", "question": "کدام گزینه؟"}[[/FILE_TOOL]]'
        )
        self.assertEqual(calls[0]["tool"], "ask_user")
        self.assertEqual(calls[0]["question"], "کدام گزینه؟")

    def test_short_ask_user_block_is_parsed(self):
        calls = editor.parse_tool_calls(
            '[[ask_user]]{"question": "نام فایل چیست؟"}[[/ask_user]]'
        )
        self.assertEqual(calls[0]["tool"], "ask_user")
        self.assertEqual(calls[0]["question"], "نام فایل چیست؟")

    def test_stream_hides_tool_block(self):
        raw = 'یک لحظه صبر کن [[ask_user]]{"question": "x"}[[/ask_user]]'
        self.assertEqual(editor.stream_visible_text(raw), "یک لحظه صبر کن")


class AskUserToolTests(unittest.TestCase):
    class Root:
        def after(self, delay, fn):
            fn()

    def make_app(self, answer="گزینهٔ دوم"):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.Root()
        app._web_data_seen = False
        app.file_access_var = FakeVar(False)
        app.web_access_var = FakeVar(False)
        app.internet_var = FakeVar(False)
        app.work_dir = lambda: editor.BASE_DIR
        app.chats = []
        app.steps = []
        app.history_added = []
        app.append_chat = lambda role, text: app.chats.append((role, text))
        app.append_step = lambda text, status: app.steps.append((text, status))
        app._set_activity = lambda *a, **k: None
        app._add_history = lambda role, content: app.history_added.append((role, content))
        app.asked_questions = []
        app._ask_approval = lambda *a, **k: self.fail("ask_user must not ask approval")
        app._ensure_access = lambda *a, **k: self.fail("ask_user must not ask access")
        app._ask_user_question = lambda q, c: app.asked_questions.append(q) or answer
        return app

    def test_ask_user_returns_answer_and_records_chat(self):
        app = self.make_app("گزینهٔ دوم")
        result = app._handle_tool(
            {"tool": "ask_user", "question": "کدام گزینه را می‌خواهی؟"},
            threading.Event(),
        )
        self.assertIn("گزینهٔ دوم", result)
        self.assertEqual(app.asked_questions, ["کدام گزینه را می‌خواهی؟"])
        self.assertIn(("پرسش", "کدام گزینه را می‌خواهی؟"), app.chats)
        self.assertIn(("شما", "گزینهٔ دوم"), app.chats)
        self.assertIn(("user", "گزینهٔ دوم"), app.history_added)

    def test_empty_question_is_an_error(self):
        app = self.make_app()
        result = app._handle_tool({"tool": "ask_user", "question": "   "}, threading.Event())
        self.assertTrue(result.startswith("[خطا"))
        self.assertEqual(app.asked_questions, [])

    def test_cancelled_or_unanswered_question_is_an_error(self):
        app = self.make_app(None)
        result = app._handle_tool(
            {"tool": "ask_user", "question": "سؤال؟"}, threading.Event()
        )
        self.assertTrue(result.startswith("[خطا"))
        self.assertIn("جواب نداد", result)

    def test_question_is_cleaned_of_bidi_marks(self):
        app = self.make_app("بله")
        result = app._handle_tool(
            {"tool": "ask_user", "question": "\u200fسؤال؟\u200f"},
            threading.Event(),
        )
        self.assertIn("بله", result)
        self.assertEqual(app.asked_questions, ["سؤال؟"])


class AskUserLoopTests(unittest.TestCase):
    def test_local_tool_loop_runs_ask_user_without_file_or_web_access(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.file_access_var = FakeVar(False)
        app.web_access_var = FakeVar(False)
        app._system_with_skills = lambda s: s
        app.work_dir = lambda: editor.BASE_DIR
        calls = []
        seen_system = []

        def handle_tool(call, cancel):
            calls.append(dict(call))
            return "پاسخ کاربر به سؤال «کدام؟»: اول"

        app._handle_tool = handle_tool
        original = editor.chat_messages
        replies = [
            '[[FILE_TOOL]]{"tool": "ask_user", "question": "کدام؟"}[[/FILE_TOOL]]',
            "جواب نهایی",
        ]

        def fake_chat(model, messages, cancel, **kwargs):
            self.assertIsNone(kwargs.get("tools"))
            seen_system.append(messages[0]["content"])
            return replies.pop(0)

        editor.chat_messages = fake_chat
        self.addCleanup(lambda: setattr(editor, "chat_messages", original))
        answer = app._answer_with_tools(
            "کار را انجام بده", "SYS", "local-model", None, threading.Event(),
            history=[],
        )
        self.assertEqual(answer, "جواب نهایی")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "ask_user")
        self.assertIn("ask_user", seen_system[0])
        self.assertIn(editor.ASK_TOOL_SYSTEM, seen_system[0])


class ExplicitApprovalTests(unittest.TestCase):
    class Root:
        def after(self, delay, fn):
            fn()

    def make_app(self, file_access_on):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.Root()
        app.file_access_var = FakeVar(file_access_on)
        app.web_access_var = FakeVar(False)
        app._web_data_seen = False
        return app

    def patch_ask(self, answer, asked):
        old = editor.messagebox.askyesno
        editor.messagebox.askyesno = lambda title, text, **k: asked.append((title, text)) or answer
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old))

    def test_explicit_approval_classification(self):
        source = os.path.join(editor.APP_DIR, "editor.py")
        skill_file = os.path.join(editor.APP_DIR, "skills", "x.md")
        project_file = os.path.join(editor.BASE_DIR, "notes.txt")
        self.assertTrue(editor.requires_explicit_approval("write_file", source))
        self.assertTrue(editor.requires_explicit_approval("edit_file", source))
        self.assertTrue(editor.requires_explicit_approval("write_file", skill_file))
        self.assertFalse(editor.requires_explicit_approval("write_file", project_file))
        self.assertTrue(editor.requires_explicit_approval("write_skill", "rule"))
        self.assertTrue(editor.requires_explicit_approval("set_skill_enabled", "rule"))
        self.assertFalse(editor.requires_explicit_approval("list_skills", "rule"))

    def test_self_edit_always_asks_even_when_file_access_is_on(self):
        asked = []
        self.patch_ask(True, asked)
        app = self.make_app(True)
        source = os.path.join(editor.APP_DIR, "editor.py")
        call = {"tool": "edit_file", "path": source, "old": "a", "new": "b"}
        self.assertTrue(app._ask_approval("edit_file", source, call, threading.Event()))
        self.assertEqual(len(asked), 1)
        self.assertIn("خود برنامه", asked[0][0])
        self.assertIn(source, asked[0][1])

    def test_self_edit_denied_when_user_says_no(self):
        asked = []
        self.patch_ask(False, asked)
        app = self.make_app(True)
        source = os.path.join(editor.APP_DIR, "editor.py")
        call = {"tool": "write_file", "path": source, "content": "x"}
        self.assertFalse(app._ask_approval("write_file", source, call, threading.Event()))
        self.assertEqual(len(asked), 1)

    def test_skill_change_always_asks_even_when_file_access_is_on(self):
        asked = []
        self.patch_ask(True, asked)
        app = self.make_app(True)
        call = {"tool": "write_skill", "name": "short", "content": "کوتاه"}
        self.assertTrue(app._ask_approval("write_skill", "short", call, threading.Event()))
        self.assertEqual(len(asked), 1)
        self.assertIn("مهارت", asked[0][0])
        self.assertTrue(app._ask_approval(
            "set_skill_enabled", "short", {"tool": "set_skill_enabled", "name": "short", "enabled": True},
            threading.Event(),
        ))
        self.assertEqual(len(asked), 2)

    def test_ordinary_project_file_still_skips_dialog_when_access_on(self):
        asked = []
        self.patch_ask(False, asked)
        app = self.make_app(True)
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "notes.txt")
            call = {"tool": "write_file", "path": target, "content": "x"}
            self.assertTrue(app._ask_approval("write_file", target, call, threading.Event()))
        self.assertEqual(asked, [])

    def test_ordinary_project_file_asks_when_access_off(self):
        asked = []
        self.patch_ask(False, asked)
        app = self.make_app(False)
        with tempfile.TemporaryDirectory() as tmp:
            target = os.path.join(tmp, "notes.txt")
            call = {"tool": "write_file", "path": target, "content": "x"}
            self.assertFalse(app._ask_approval("write_file", target, call, threading.Event()))
        self.assertEqual(len(asked), 1)


if __name__ == "__main__":
    unittest.main()
