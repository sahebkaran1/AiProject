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


class AskUserOptionParsingTests(unittest.TestCase):
    def test_inline_numbered_question_is_split_into_choices(self):
        stem, choices = editor.split_question_options(
            "چه تخصصی داری؟ 1. رایانه 2. آرایشگری 3. رانندگی 4. توضیح کاربر"
        )
        self.assertEqual(stem, "چه تخصصی داری؟")
        self.assertEqual(choices, ["رایانه", "آرایشگری", "رانندگی"])

    def test_multiline_and_bulleted_choices(self):
        stem, choices = editor.split_question_options(
            "کدام شهر را می‌خواهی؟\n۱. تهران\n۲. شیراز\n۳) مشهد"
        )
        self.assertEqual(stem, "کدام شهر را می‌خواهی؟")
        self.assertEqual(choices, ["تهران", "شیراز", "مشهد"])

        stem, choices = editor.split_question_options(
            "کدام زبان؟\n- پایتون\n- جاوااسکریپت\n- توضیح کاربر"
        )
        self.assertEqual(stem, "کدام زبان؟")
        self.assertEqual(choices, ["پایتون", "جاوااسکریپت"])

    def test_explicit_options_argument_wins_and_free_text_is_added_by_ui(self):
        stem, choices = editor.split_question_options(
            "چه تخصصی داری؟",
            ["رایانه", "آرایشگری", "رانندگی", "توضیح کاربر"],
        )
        self.assertEqual(stem, "چه تخصصی داری؟")
        self.assertEqual(choices, ["رایانه", "آرایشگری", "رانندگی"])

    def test_options_string_and_duplicates_and_limit(self):
        _, choices = editor.split_question_options("کدام؟", "اول | دوم | اول")
        self.assertEqual(choices, ["اول", "دوم"])
        _, many = editor.split_question_options(
            "کدام؟", ["گزینه %d" % i for i in range(20)]
        )
        self.assertEqual(len(many), editor.MAX_QUESTION_OPTIONS)
        self.assertEqual(editor.FREE_TEXT_OPTION, "توضیح کاربر")

    def test_plain_question_has_no_choices(self):
        self.assertEqual(
            editor.split_question_options("نام پروژه چیست؟"),
            ("نام پروژه چیست؟", []),
        )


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
        app._show_tool_activity = lambda *a, **k: None
        app._add_history = lambda role, content: app.history_added.append((role, content))
        app.asked_questions = []
        app._ask_approval = lambda *a, **k: self.fail("ask_user must not ask approval")
        app._ensure_access = lambda *a, **k: self.fail("ask_user must not ask access")
        app._ask_user_question = (
            lambda question, cancel, options=None:
            app.asked_questions.append((question, options)) or answer
        )
        return app

    def test_ask_user_returns_answer_and_records_question_in_history(self):
        app = self.make_app("گزینهٔ دوم")
        result = app._handle_tool(
            {"tool": "ask_user", "question": "کدام گزینه را می‌خواهی؟"},
            threading.Event(),
        )
        self.assertIn("گزینهٔ دوم", result)
        self.assertIn("کدام گزینه را می‌خواهی؟", result)
        self.assertEqual(app.asked_questions, [("کدام گزینه را می‌خواهی؟", None)])
        # The question bubble and the user's answer bubble are drawn by the
        # in-chat UI itself; _handle_tool only adds its own tool result bubble.
        self.assertEqual(len(app.chats), 1)
        self.assertEqual(app.chats[0][0], "پرسش")
        self.assertIn("گزینهٔ دوم", app.chats[0][1])
        self.assertEqual(
            app.history_added,
            [
                ("assistant", "سؤال از کاربر: کدام گزینه را می‌خواهی؟"),
                ("user", "گزینهٔ دوم"),
            ],
        )

    def test_options_are_passed_to_the_in_chat_question(self):
        app = self.make_app("رایانه")
        result = app._handle_tool(
            {
                "tool": "ask_user",
                "question": "چه تخصصی داری؟",
                "options": ["رایانه", "آرایشگری", "رانندگی", "توضیح کاربر"],
            },
            threading.Event(),
        )
        self.assertIn("رایانه", result)
        self.assertIn("چه تخصصی داری؟", result)
        self.assertEqual(
            app.asked_questions,
            [("چه تخصصی داری؟", ["رایانه", "آرایشگری", "رانندگی", "توضیح کاربر"])],
        )

    def test_choices_alias_is_passed_as_options(self):
        app = self.make_app("دوم")
        app._handle_tool(
            {"tool": "ask_user", "question": "کدام؟", "choices": ["اول", "دوم"]},
            threading.Event(),
        )
        self.assertEqual(app.asked_questions, [("کدام؟", ["اول", "دوم"])])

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

    def test_cancelled_task_does_not_show_the_question(self):
        app = self.make_app("بله")
        cancel = threading.Event()
        cancel.set()
        result = app._handle_tool({"tool": "ask_user", "question": "سؤال؟"}, cancel)
        self.assertTrue(result.startswith("[خطا"))
        self.assertIn("لغو شد", result)
        self.assertEqual(app.asked_questions, [])

    def test_question_is_cleaned_of_bidi_marks(self):
        app = self.make_app("بله")
        result = app._handle_tool(
            {"tool": "ask_user", "question": "\u200fسؤال؟\u200f"},
            threading.Event(),
        )
        self.assertIn("بله", result)
        self.assertEqual(app.asked_questions, [("سؤال؟", None)])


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
