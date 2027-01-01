# -*- coding: utf-8 -*-
"""Tests for the model picker, charts, stages, app context and app control.

Run from the project root:
    python -m unittest tests.test_chat_control
"""

import importlib.util
import os
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_chatctl", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class FakeVar:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class FakeRoot:
    def after(self, delay, func):
        func()


class FakeCombo(dict):
    def __init__(self):
        super().__init__()
        self.state = "readonly"

    def configure(self, **kwargs):
        self.state = kwargs.get("state", self.state)


class FakeCanvas:
    def __init__(self):
        self.items = []

    def create_rectangle(self, *args, **kwargs):
        self.items.append(("rect", args))

    def create_line(self, *args, **kwargs):
        self.items.append(("line", args))

    def create_oval(self, *args, **kwargs):
        self.items.append(("oval", args))

    def create_arc(self, *args, **kwargs):
        self.items.append(("arc", args))

    def create_text(self, *args, **kwargs):
        self.items.append(("text", args))


def make_app(providers=None, local_models=None, used=None):
    app = editor.EditorApp.__new__(editor.EditorApp)
    app.root = FakeRoot()
    app.online_config = {
        "use_online": True,
        "providers": list(providers or []),
    }
    app.online_var = FakeVar(True)
    app.internet_var = FakeVar(True)
    app.file_access_var = FakeVar(False)
    app.steps_var = FakeVar(False)
    app.busy = False
    app.model_combo = FakeCombo()
    app.model_combo["values"] = []
    app.model_var = FakeVar("")
    app.active_model_label = mock.Mock()
    app._local_models = list(local_models or [])
    app._local_model = ""
    app._stage = 5
    app._task_context = None
    app.status_label = mock.Mock()
    app.activity_label = None
    app.activity_bar = None
    app.append_chat = mock.Mock()
    app.append_step = mock.Mock()
    app._set_activity = mock.Mock()
    app.work_dir = lambda: ROOT
    app._start_new_chat = mock.Mock()
    app._toggle_steps = mock.Mock()
    app._set_internet_permission = mock.Mock()
    app._on_toggle_file_access = mock.Mock()
    app.open_online_settings = mock.Mock()
    app.open_skills_dialog = mock.Mock()
    app.open_user_info_dialog = mock.Mock()
    app.open_mt5_settings = mock.Mock()
    app._asked = []
    app._ask_approval = lambda tool, target, call, cancel: app._asked.append(call) or True
    if used is not None:
        editor.LAST_ONLINE_USED.update(used)
    return app


class ModelPickerTests(unittest.TestCase):
    def setUp(self):
        self.original_used = dict(editor.LAST_ONLINE_USED)
        self.addCleanup(lambda: editor.LAST_ONLINE_USED.update(self.original_used))
        patcher = mock.patch.object(editor, "save_online_config", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.providers = [
            {"name": "اول", "base_url": "https://a.test/v1", "model": "m1", "api_key": "k", "enabled": True},
            {"name": "دوم", "base_url": "https://b.test/v1", "model": "m2", "api_key": "k", "enabled": True},
        ]

    def test_choices_list_online_models_in_try_order(self):
        online = {"use_online": True, "providers": self.providers}
        editor.LAST_ONLINE_USED.update(name="دوم", model="m2")
        choices = editor.online_model_choices(online)
        self.assertEqual(
            choices,
            ["آنلاین: دوم / m2", "آنلاین: اول / m1"],
        )
        self.assertEqual(
            editor.find_online_choice(online, choices[0])["name"], "دوم"
        )
        self.assertIsNone(editor.find_online_choice(online, "آنلاین: هیچ / x"))

    def test_picker_shows_online_and_local_models(self):
        app = make_app(self.providers, ["qwen2.5:7b"])
        app._refresh_model_choices()
        self.assertEqual(
            app.model_combo["values"],
            ["آنلاین: اول / m1", "آنلاین: دوم / m2", "qwen2.5:7b"],
        )

    def test_selecting_online_model_puts_it_first_and_keeps_fallback(self):
        app = make_app(self.providers, ["qwen2.5:7b"], used={"name": "اول", "model": "m1"})
        app._refresh_model_choices()
        app.model_var.set("آنلاین: دوم / m2")
        with mock.patch.object(editor, "save_online_config", return_value=True) as save:
            app._on_model_selected()
        self.assertTrue(app.online_var.get())
        self.assertEqual(editor.LAST_ONLINE_USED["name"], "دوم")
        self.assertEqual(editor.LAST_ONLINE_USED["model"], "m2")
        ordered = editor.enabled_online_providers(app.online_config)
        self.assertEqual([p["name"] for p in ordered], ["دوم", "اول"])
        self.assertEqual(app.online_config["use_online"], True)
        save.assert_called()

    def test_selecting_local_model_turns_online_off(self):
        app = make_app(self.providers, ["qwen2.5:7b"], used={"name": "اول", "model": "m1"})
        app._refresh_model_choices()
        app.model_var.set("qwen2.5:7b")
        saved = {}
        with mock.patch.object(
            editor, "save_online_config",
            side_effect=lambda cfg, quiet=True: saved.update(cfg) or True,
        ):
            app._on_model_selected()
        self.assertFalse(app.online_var.get())
        self.assertEqual(app._local_model, "qwen2.5:7b")
        self.assertEqual(saved["use_online"], False)
        self.assertEqual(saved["local_model"], "qwen2.5:7b")


class ChartTests(unittest.TestCase):
    def test_parse_chart_spec_accepts_bar_line_and_pie(self):
        for kind in ("bar", "line", "pie"):
            spec, err = editor.parse_chart_spec({
                "type": kind, "title": "فروش", "labels": ["فروردین", "اردیبهشت"],
                "values": [12, "7.5"], "caption": "فروش کم شد.",
            })
            self.assertIsNone(err)
            self.assertEqual(spec["type"], kind)
            self.assertEqual(spec["values"], [12.0, 7.5])
            self.assertEqual(spec["caption"], "فروش کم شد.")

    def test_parse_chart_spec_rejects_bad_input(self):
        bad = [
            {"type": "radar", "labels": ["a"], "values": [1]},
            {"type": "bar", "labels": ["a"], "values": ["x"]},
            {"type": "bar", "labels": ["a", "b"], "values": [1]},
            {"type": "bar", "labels": ["a"], "values": []},
            {"type": "bar", "labels": ["a"] * 25, "values": [1] * 25},
        ]
        for call in bad:
            spec, err = editor.parse_chart_spec(call)
            self.assertIsNone(spec, call)
            self.assertTrue(err.startswith("[خطا"), call)

    def test_draw_chart_canvas_draws_each_type(self):
        labels = ["یک", "دو", "سه"]
        values = [4, -1, 2]
        for kind, marker in (("bar", "rect"), ("line", "line"), ("pie", "arc")):
            canvas = FakeCanvas()
            editor.EditorApp._draw_chart_canvas(
                None, canvas,
                {"type": kind, "labels": labels, "values": values, "unit": "%"},
                400, 200,
            )
            kinds = [item[0] for item in canvas.items]
            self.assertIn(marker, kinds, kind)
            self.assertIn("text", kinds, kind)

    def test_show_chart_returns_clear_sentence(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = FakeRoot()
        app._append_chart_bubble = mock.Mock()
        ok, message = app._show_chart({
            "type": "bar", "title": "سود", "labels": ["a", "b"],
            "values": [1, 2], "caption": "سود دو برابر شد.",
        })
        self.assertTrue(ok)
        self.assertIn("نمودار «سود»", message)
        self.assertIn("سود دو برابر شد.", message)
        app._append_chart_bubble.assert_called_once()
        ok, message = app._show_chart({"type": "bad", "labels": ["a"], "values": [1]})
        self.assertFalse(ok)
        self.assertTrue(message.startswith("[خطا"))


class StageTests(unittest.TestCase):
    def test_stage_status_text_shows_stage_number_and_detail(self):
        self.assertEqual(
            editor.stage_status_text(1, "تحلیل"),
            "مرحله 1 از 5: درک درخواست — تحلیل",
        )
        self.assertEqual(editor.stage_status_text(9), "مرحله 5 از 5: آماده")
        self.assertEqual(editor.stage_status_text("bad"), "مرحله 1 از 5: درک درخواست")

    def test_set_stage_updates_status_label(self):
        app = make_app()
        app.status_label = mock.Mock()
        app._set_stage(3, "اجرای مرحله 1 از 2")
        text = app.status_label.configure.call_args[1]["text"]
        self.assertIn("مرحله 3 از 5: اجرا", text)
        self.assertIn("اجرای مرحله 1 از 2", text)
        self.assertEqual(app._stage, 3)


class AppContextTests(unittest.TestCase):
    def test_build_app_context_lists_models_skills_and_user(self):
        text = editor.build_app_context(
            work_dir="E:/proj",
            online_config={"use_online": True, "providers": [
                {"name": "الف", "base_url": "https://a/v1", "model": "m1", "api_key": "k", "enabled": True},
            ]},
            user_info="نام من علی است.",
            skills=["code-review", "short-answer"],
            enabled_skills={"short-answer"},
            mt5_info={"mql5_ok": True, "terminal": "terminal64.exe"},
            git_branch="main", git_commit="آخرین کار",
            extra_files=["README.md", "tools"],
        )
        for part in ("E:/proj", "الف / m1", "short-answer", "علی", "شاخه main",
                     "آخرین کار", "MetaTrader 5: آماده", "README.md"):
            self.assertIn(part, text)
        self.assertNotIn("code-review", text)
        self.assertNotIn("api_key", text)

    def test_collect_app_context_works_on_real_project(self):
        text = editor.collect_app_context(ROOT)
        self.assertIn("AIPROJECT", text)
        self.assertIn(ROOT, text)


class ControlAppTests(unittest.TestCase):
    def setUp(self):
        self.original_used = dict(editor.LAST_ONLINE_USED)
        self.addCleanup(lambda: editor.LAST_ONLINE_USED.update(self.original_used))
        patcher = mock.patch.object(editor, "save_online_config", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.providers = [
            {"name": "اول", "base_url": "https://a.test/v1", "model": "m1", "api_key": "k", "enabled": True},
            {"name": "دوم", "base_url": "https://b.test/v1", "model": "m2", "api_key": "k", "enabled": True},
        ]

    def test_status_shows_stage_and_permissions(self):
        app = make_app(self.providers)
        app._refresh_model_choices()
        ok, text = app._control_app({"action": "status"}, None)
        self.assertTrue(ok)
        self.assertIn("مرحله 5 از 5: آماده", text)
        self.assertIn("سرویس‌های آنلاین آماده: 2", text)
        self.assertIn("دسترسی اینترنت: فعال", text)
        self.assertIn("دسترسی فایل: غیرفعال", text)

    def test_models_lists_online_and_local(self):
        app = make_app(self.providers, ["qwen2.5:7b"])
        ok, text = app._control_app({"action": "models"}, None)
        self.assertTrue(ok)
        self.assertIn("آنلاین: اول / m1", text)
        self.assertIn("آنلاین: دوم / m2", text)
        self.assertIn("qwen2.5:7b", text)

    def test_select_model_by_provider_name_or_model(self):
        app = make_app(self.providers, used={"name": "اول", "model": "m1"})
        ok, text = app._control_app({"action": "select_model", "value": "دوم"}, None)
        self.assertTrue(ok)
        self.assertIn("دوم", text)
        self.assertEqual(editor.LAST_ONLINE_USED["name"], "دوم")
        self.assertEqual(editor.LAST_ONLINE_USED["model"], "m2")
        ok, text = app._control_app({"action": "select_model", "value": "m1"}, None)
        self.assertTrue(ok)
        self.assertEqual(editor.LAST_ONLINE_USED["name"], "اول")

    def test_select_unknown_model_is_an_error(self):
        app = make_app(self.providers, ["qwen2.5:7b"])
        ok, text = app._control_app({"action": "select_model", "value": "nope"}, None)
        self.assertFalse(ok)
        self.assertIn("پیدا نشد", text)

    def test_open_settings_and_unknown_action(self):
        app = make_app(self.providers)
        ok, _ = app._control_app({"action": "open_online_settings"}, None)
        self.assertTrue(ok)
        app.open_online_settings.assert_called_once()
        ok, _ = app._control_app({"action": "open_mt5_settings"}, None)
        self.assertTrue(ok)
        app.open_mt5_settings.assert_called_once()
        ok, text = app._control_app({"action": "fly"}, None)
        self.assertFalse(ok)
        self.assertIn("نامعتبر", text)

    def test_show_steps_and_permissions(self):
        app = make_app(self.providers)
        ok, text = app._control_app({"action": "show_steps", "value": "true"}, None)
        self.assertTrue(ok)
        self.assertTrue(app.steps_var.get())
        app._toggle_steps.assert_called_once()
        ok, text = app._control_app({"action": "set_internet", "value": "false"}, None)
        self.assertTrue(ok)
        self.assertIn("غیرفعال", text)
        app._set_internet_permission.assert_called_once_with(False)
        ok, text = app._control_app({"action": "set_files", "value": "true"}, None)
        self.assertTrue(ok)
        self.assertTrue(app.file_access_var.get())
        app._on_toggle_file_access.assert_called_once()
        ok, text = app._control_app({"action": "set_files", "value": "maybe"}, None)
        self.assertFalse(ok)

    def test_new_chat_uses_given_folder(self):
        app = make_app(self.providers)
        with tempfile.TemporaryDirectory() as tmp:
            ok, _ = app._control_app({"action": "new_chat", "value": tmp}, None)
            self.assertTrue(ok)
            app._start_new_chat.assert_called_once_with(tmp)
        ok, text = app._control_app({"action": "new_chat", "value": "Z:/no/such/dir"}, None)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
