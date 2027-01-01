# -*- coding: utf-8 -*-
"""Tests for MetaTrader 5 / MQL5 support in tools/editor.py.

All tests use temporary folders and mocked process/launch helpers. They never
start a real MetaTrader 5 terminal, MetaEditor, or Strategy Tester, and never
touch the real user's MT5 folders, config, backups, or run logs.
"""

import importlib.util
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_mt5", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


class FakeVar:
    def __init__(self, value=False):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


def write_bytes(path, data):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def utf16le_bom(text):
    return b"\xff\xfe" + text.encode("utf-16-le")


def read_text(path, encoding="utf-8"):
    with open(path, "r", encoding=encoding) as f:
        return f.read()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


class Mt5TreeCase(unittest.TestCase):
    """Creates an isolated fake MT5 install and patches MT5 global folders."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

        saved = {}
        for name, leaf in (
            ("MT5_CONFIG_PATH", "mt5_config.json"),
            ("MT5_BACKUP_DIR", "mt5_backups"),
            ("MT5_RUN_DIR", "mt5_runs"),
        ):
            saved[name] = getattr(editor, name)
            setattr(editor, name, os.path.join(self.tmp, leaf))
        self.addCleanup(self._restore_globals, saved)

        self.term, self.data, self.mql5 = self.make_tree()
        self.cfg = {
            "terminal_dir": self.term,
            "data_dir": self.data,
            "mql5_dir": self.mql5,
        }
        self.info = {
            "found": True,
            "source": "config",
            "terminal_dir": self.term,
            "terminal": os.path.join(self.term, "terminal64.exe"),
            "metaeditor": os.path.join(self.term, "metaeditor64.exe"),
            "tester": os.path.join(self.term, "metatester64.exe"),
            "data_dir": self.data,
            "mql5_dir": self.mql5,
            "mql5_ok": True,
            "portable": False,
        }

    def _restore_globals(self, saved):
        for name, value in saved.items():
            setattr(editor, name, value)

    def make_tree(self, root=None, name="MetaTrader 5", portable=False, with_origin=True):
        root = root or self.tmp
        term = os.path.join(root, name)
        os.makedirs(term, exist_ok=True)
        for exe in ("terminal64.exe", "metaeditor64.exe", "metatester64.exe"):
            write_bytes(os.path.join(term, exe), b"MZ")
        if portable:
            data = term
            os.makedirs(os.path.join(data, "MQL5", "Experts"), exist_ok=True)
            os.makedirs(os.path.join(data, "MQL5", "Include"), exist_ok=True)
        else:
            data = os.path.join(root, "MetaQuotes", "Terminal", "INSTANCE1")
            os.makedirs(os.path.join(data, "MQL5", "Experts"), exist_ok=True)
            os.makedirs(os.path.join(data, "MQL5", "Include"), exist_ok=True)
            if with_origin:
                write_bytes(os.path.join(data, "origin.txt"), utf16le_bom(term))
        return term, data, os.path.join(data, "MQL5")

    def cfg_for(self, term, data):
        return {
            "terminal_dir": term,
            "data_dir": data,
            "mql5_dir": os.path.join(data, "MQL5"),
        }

    def write_mql5(self, rel, text, encoding="utf-8"):
        path = os.path.join(self.mql5, *rel.split("\\"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if encoding == "utf-16-le":
            write_bytes(path, utf16le_bom(text))
        else:
            write_bytes(path, text.encode(encoding))
        return path


class Mt5ConfigTests(Mt5TreeCase):
    def test_save_and_load_round_trip_trims_values(self):
        self.assertTrue(editor.save_mt5_config({
            "terminal_dir": "  C:\\MT5  ",
            "data_dir": "D:\\Data",
            "mql5_dir": None,
            "extra": "ignored",
        }))
        loaded = editor.load_mt5_config()
        self.assertEqual(loaded, {
            "terminal_dir": "C:\\MT5",
            "data_dir": "D:\\Data",
            "mql5_dir": "",
        })

    def test_missing_or_broken_config_gives_empty_values(self):
        self.assertEqual(
            editor.load_mt5_config(),
            {"terminal_dir": "", "data_dir": "", "mql5_dir": ""},
        )
        with open(editor.MT5_CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write("{broken json")
        self.assertEqual(
            editor.load_mt5_config(),
            {"terminal_dir": "", "data_dir": "", "mql5_dir": ""},
        )


class Mt5DetectTests(Mt5TreeCase):
    def test_explicit_config_is_used_first(self):
        info = editor.detect_mt5(config=self.cfg)
        self.assertTrue(info["found"])
        self.assertEqual(info["source"], "config")
        self.assertEqual(info["terminal_dir"], self.term)
        self.assertEqual(info["data_dir"], self.data)
        self.assertEqual(info["mql5_dir"], self.mql5)
        self.assertTrue(info["mql5_ok"])
        self.assertFalse(info["portable"])
        self.assertTrue(info["terminal"].endswith("terminal64.exe"))
        self.assertTrue(info["metaeditor"].endswith("metaeditor64.exe"))
        self.assertTrue(info["tester"].endswith("metatester64.exe"))

    def test_mql5_dir_only_infers_data_and_install_folders(self):
        info = editor.detect_mt5(config={"mql5_dir": self.mql5})
        self.assertEqual(info["data_dir"], self.data)
        self.assertEqual(info["terminal_dir"], self.data)
        self.assertEqual(info["mql5_dir"], self.mql5)

    def test_config_wins_over_environment(self):
        other_term, other_data, _ = self.make_tree(
            root=os.path.join(self.tmp, "other"), name="OtherMT5"
        )
        info = editor.detect_mt5(
            config=self.cfg,
            env={"APPDATA": "", "MT5_TERMINAL_DIR": other_term},
            appdata_dir="",
            origins_dir="",
            search_dirs=[],
        )
        self.assertEqual(info["source"], "config")
        self.assertEqual(info["terminal_dir"], self.term)

    def test_env_terminal_dir_is_used_when_config_is_empty(self):
        env_term, env_data, _ = self.make_tree(
            root=os.path.join(self.tmp, "envroot"), name="EnvMT5"
        )
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": "", "MT5_TERMINAL_DIR": env_term},
            appdata_dir="",
            origins_dir="",
            search_dirs=[],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["source"], "env")
        self.assertEqual(info["terminal_dir"], env_term)
        # No origin mapping and no MQL5 next to the terminal: not portable,
        # MQL5 is expected next to the install folder.
        self.assertEqual(info["data_dir"], env_term)
        self.assertFalse(info["mql5_ok"])

    def test_env_path_can_point_to_the_terminal_executable(self):
        env_term, env_data, _ = self.make_tree(
            root=os.path.join(self.tmp, "envroot2"), name="EnvMT5"
        )
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": "", "MT5_PATH": os.path.join(env_term, "terminal64.exe")},
            appdata_dir="",
            origins_dir="",
            search_dirs=[],
        )
        self.assertEqual(info["source"], "env")
        self.assertEqual(info["terminal_dir"], env_term)

    def test_appdata_meta_trader_and_origin_mapping(self):
        appdata = os.path.join(self.tmp, "appdata")
        term, data, mql5 = self.make_tree(root=appdata)
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": appdata},
            appdata_dir=appdata,
            origins_dir=os.path.join(appdata, "MetaQuotes", "Terminal"),
            search_dirs=[],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["source"], "appdata")
        self.assertEqual(info["terminal_dir"], term)
        self.assertEqual(info["data_dir"], data)
        self.assertEqual(info["mql5_dir"], mql5)
        self.assertTrue(info["mql5_ok"])
        self.assertFalse(info["portable"])

    def test_appdata_alpari_folder_is_found_when_default_name_missing(self):
        appdata = os.path.join(self.tmp, "appdata_alpari")
        term, data, mql5 = self.make_tree(root=appdata, name="Alpari_MT5")
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": appdata},
            appdata_dir=appdata,
            origins_dir=os.path.join(appdata, "MetaQuotes", "Terminal"),
            search_dirs=[],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["terminal_dir"], term)
        self.assertEqual(info["data_dir"], data)
        self.assertEqual(info["mql5_dir"], mql5)

    def test_portable_install_uses_terminal_folder_as_data_folder(self):
        appdata = os.path.join(self.tmp, "appdata_portable")
        term, data, mql5 = self.make_tree(
            root=appdata, name="Alpari_MT5", portable=True
        )
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": appdata},
            appdata_dir=appdata,
            origins_dir=os.path.join(appdata, "MetaQuotes", "Terminal"),
            search_dirs=[],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["terminal_dir"], term)
        self.assertEqual(info["data_dir"], term)
        self.assertTrue(info["portable"])
        self.assertEqual(info["mql5_dir"], mql5)
        self.assertTrue(info["mql5_ok"])

    def test_origin_txt_maps_install_to_its_terminal_instance(self):
        appdata = os.path.join(self.tmp, "appdata_origin")
        os.makedirs(appdata, exist_ok=True)
        installed = os.path.join(self.tmp, "ProgramFilesLike", "Broker MT5")
        for exe in ("terminal64.exe", "metaeditor64.exe"):
            write_bytes(os.path.join(installed, exe), b"MZ")
        instance = os.path.join(
            appdata, "MetaQuotes", "Terminal", "ABCDEF0123456789"
        )
        os.makedirs(os.path.join(instance, "MQL5", "Experts"), exist_ok=True)
        write_bytes(os.path.join(instance, "origin.txt"), utf16le_bom(installed))
        info = editor.detect_mt5(
            config={},
            env={"APPDATA": appdata},
            appdata_dir=appdata,
            origins_dir=os.path.join(appdata, "MetaQuotes", "Terminal"),
            search_dirs=[],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["source"], "origin.txt")
        self.assertEqual(info["terminal_dir"], installed)
        self.assertEqual(info["data_dir"], instance)
        self.assertEqual(info["mql5_dir"], os.path.join(instance, "MQL5"))
        self.assertTrue(info["mql5_ok"])
        self.assertFalse(info["portable"])

    def test_origin_txt_accepts_utf8_text(self):
        instance = os.path.join(self.tmp, "origin_utf8", "INSTANCE")
        os.makedirs(instance, exist_ok=True)
        target = os.path.join(self.tmp, "TargetDir", "MetaTrader 5")
        write_bytes(os.path.join(instance, "origin.txt"), (target + "\r\n").encode("utf-8"))
        entries = editor._mt5_origin_entries(os.path.dirname(instance))
        self.assertEqual(entries, [(os.path.normpath(instance), os.path.normpath(target))])

    def test_search_dirs_scan_finds_program_folder(self):
        prog = os.path.join(self.tmp, "Program Files")
        term = os.path.join(prog, "MetaTrader 5")
        os.makedirs(term, exist_ok=True)
        write_bytes(os.path.join(term, "terminal64.exe"), b"MZ")
        empty = os.path.join(self.tmp, "empty_appdata")
        os.makedirs(empty, exist_ok=True)
        info = editor.detect_mt5(
            config={},
            env={},
            appdata_dir=empty,
            origins_dir="",
            search_dirs=[prog],
        )
        self.assertTrue(info["found"])
        self.assertEqual(info["source"], "scan")
        self.assertEqual(info["terminal_dir"], term)

    def test_not_found_returns_empty_paths(self):
        empty = os.path.join(self.tmp, "empty_appdata2")
        os.makedirs(empty, exist_ok=True)
        info = editor.detect_mt5(
            config={},
            env={},
            appdata_dir=empty,
            origins_dir="",
            search_dirs=[],
        )
        self.assertFalse(info["found"])
        self.assertEqual(info["terminal_dir"], "")
        self.assertEqual(info["data_dir"], "")
        self.assertEqual(info["mql5_dir"], "")
        self.assertFalse(info["mql5_ok"])
        self.assertEqual(info["source"], "")
        text = editor.mt5_status_text(info)
        self.assertIn("پیدا نشد", text)
        self.assertIn("تنظیمات MetaTrader 5", text)

    def test_status_text_shows_paths_and_portable_mode(self):
        text = editor.mt5_status_text(self.info)
        self.assertIn("پیدا شد", text)
        self.assertIn(self.term, text)
        self.assertIn(self.mql5, text)
        self.assertIn("portable: خیر", text)

        portable = dict(self.info, data_dir=self.term, portable=True)
        self.assertIn("portable: بله", editor.mt5_status_text(portable))

        no_mql5 = dict(self.info, mql5_dir=os.path.join(self.tmp, "nope"), mql5_ok=False)
        text = editor.mt5_status_text(no_mql5)
        self.assertIn("پوشهٔ MQL5 پیدا نشد", text)

        no_editor = dict(self.info, metaeditor="")
        self.assertIn("MetaEditor64.exe پیدا نشد", editor.mt5_status_text(no_editor))

    def test_bool_helper_understands_persian_and_latin_values(self):
        self.assertTrue(editor._mt5_bool("true"))
        self.assertTrue(editor._mt5_bool("بله"))
        self.assertTrue(editor._mt5_bool(1))
        self.assertFalse(editor._mt5_bool("0"))
        self.assertFalse(editor._mt5_bool("خیر"))
        self.assertFalse(editor._mt5_bool(None))
        self.assertTrue(editor._mt5_bool("", default=True))


class Mt5PathSafetyTests(Mt5TreeCase):
    def test_relative_mql5_paths_resolve_inside_mql5(self):
        path, err = editor._mt5_resolve_path("Experts\\MyEA.mq5", self.mql5)
        self.assertIsNone(err)
        self.assertEqual(path, os.path.join(self.mql5, "Experts", "MyEA.mq5"))

        path, err = editor._mt5_resolve_path("Experts/MyEA.mq5", self.mql5)
        self.assertIsNone(err)
        self.assertEqual(path, os.path.join(self.mql5, "Experts", "MyEA.mq5"))

    def test_leading_mql5_and_dot_segments_are_normalized(self):
        path, err = editor._mt5_resolve_path("MQL5\\Experts\\A.mq5", self.mql5)
        self.assertIsNone(err)
        self.assertEqual(path, os.path.join(self.mql5, "Experts", "A.mq5"))

        path, err = editor._mt5_resolve_path("Experts\\.\\sub\\..\\A.mq5", self.mql5)
        self.assertIsNone(err)
        self.assertEqual(path, os.path.join(self.mql5, "Experts", "A.mq5"))

    def test_root_is_allowed_only_when_requested(self):
        path, err = editor._mt5_resolve_path("", self.mql5, allow_root=True)
        self.assertIsNone(err)
        self.assertEqual(path, self.mql5)
        for raw in ("", ".", "MQL5"):
            path, err = editor._mt5_resolve_path(raw, self.mql5, allow_root=False)
            self.assertIsNotNone(err)
            self.assertEqual(path, "")

    def test_traversal_and_outside_absolute_paths_are_rejected(self):
        for raw in (
            "..\\evil.mq5",
            "Experts\\..\\..\\evil.mq5",
            "..\\..\\outside.txt",
            os.path.join(self.tmp, "outside.mq5"),
        ):
            path, err = editor._mt5_resolve_path(raw, self.mql5)
            self.assertEqual(path, "", raw)
            self.assertIsNotNone(err, raw)
            self.assertIn("داخل پوشهٔ MQL5", err)

    def test_absolute_path_inside_mql5_is_allowed(self):
        inside = os.path.join(self.mql5, "Experts", "Abs.mq5")
        path, err = editor._mt5_resolve_path(inside, self.mql5)
        self.assertIsNone(err)
        self.assertEqual(path, inside)

    def test_control_characters_are_rejected(self):
        for raw in ("Experts\\bad\x00.mq5", "Experts\\bad\n.mq5", "Experts\\bad\t.mq5"):
            path, err = editor._mt5_resolve_path(raw, self.mql5)
            self.assertEqual(path, "")
            self.assertIn("کاراکتر غیرمجاز", err)

    def test_write_extensions_are_limited_to_mq5_and_mqh(self):
        self.assertIsNone(editor._mt5_write_ext_error("C:\\x\\A.mq5"))
        self.assertIsNone(editor._mt5_write_ext_error("C:\\x\\A.MQH"))
        for name in ("A.ex5", "A.txt", "A.py", "A.mq4", "A"):
            self.assertIsNotNone(
                editor._mt5_write_ext_error("C:\\x\\" + name), name
            )

    def test_resolve_expert_requires_existing_ex5_under_experts(self):
        experts = os.path.join(self.mql5, "Experts")
        self.write_mql5("Experts\\MyEA.mq5", "int OnInit(){return(0);}")
        # .mq5 without .ex5 must point the model to compile_mql5 first.
        name, err = editor._mt5_resolve_expert("MyEA", self.mql5)
        self.assertEqual(name, "")
        self.assertIn("compile_mql5", err)
        self.assertIn(".ex5", err)

        self.write_mql5("Experts\\MyEA.ex5", "compiled")
        for raw in ("MyEA", "MyEA.mq5", "Experts\\MyEA.mq5", "Experts\\MyEA"):
            name, err = editor._mt5_resolve_expert(raw, self.mql5)
            self.assertIsNone(err, raw)
            self.assertEqual(name, "MyEA", raw)

        self.write_mql5("Experts\\pilot\\pilot.mq5", "x")
        self.write_mql5("Experts\\pilot\\pilot.ex5", "x")
        name, err = editor._mt5_resolve_expert("pilot\\pilot.mq5", self.mql5)
        self.assertIsNone(err)
        self.assertEqual(name, "pilot\\pilot")

        # Absolute path inside Experts works too.
        abs_ea = os.path.join(experts, "MyEA.ex5")
        name, err = editor._mt5_resolve_expert(abs_ea, self.mql5)
        self.assertIsNone(err)
        self.assertEqual(name, "MyEA")

    def test_resolve_expert_rejects_traversal_and_non_expert_files(self):
        write_bytes(os.path.join(self.mql5, "outside.mq5"), b"x")
        write_bytes(os.path.join(self.mql5, "outside.ex5"), b"x")
        name, err = editor._mt5_resolve_expert("..\\outside.mq5", self.mql5)
        self.assertEqual(name, "")
        self.assertIn("داخل پوشهٔ MQL5\\Experts", err)

        self.write_mql5("Experts\\notes.txt", "notes")
        name, err = editor._mt5_resolve_expert("Experts\\notes.txt", self.mql5)
        self.assertEqual(name, "")
        self.assertIn("mq5", err)

        for raw in ("", "   ", "a\x00b", "MissingEA"):
            name, err = editor._mt5_resolve_expert(raw, self.mql5)
            self.assertEqual(name, "", raw)
            self.assertIsNotNone(err, raw)


class Mt5FileToolsTests(Mt5TreeCase):
    def exec_tool(self, call, cancel=None):
        return editor.execute_mt5_tool(call, cancel, config=self.cfg)

    def test_list_mt5_files_lists_folders_and_files(self):
        self.write_mql5("Experts\\A.mq5", "// a")
        self.write_mql5("Experts\\B.mqh", "// b")
        self.write_mql5("Experts\\notes.txt", "txt")
        ok, msg = self.exec_tool({"tool": "list_mt5_files", "path": "Experts"})
        self.assertTrue(ok)
        self.assertIn("A.mq5", msg)
        self.assertIn("B.mqh", msg)
        self.assertIn("notes.txt", msg)

        ok, msg = self.exec_tool(
            {"tool": "list_mt5_files", "path": "Experts", "ext": "mq5,mqh"}
        )
        self.assertTrue(ok)
        self.assertIn("A.mq5", msg)
        self.assertIn("B.mqh", msg)
        self.assertNotIn("notes.txt", msg)

    def test_list_mt5_files_root_recursive_and_subfolders(self):
        self.write_mql5("Experts\\pilot\\pilot.mq5", "x")
        self.write_mql5("Include\\my_lib.mqh", "x")
        ok, msg = self.exec_tool({"tool": "list_mt5_files"})
        self.assertTrue(ok)
        self.assertIn("Experts/", msg.replace("\\", "/"))
        self.assertIn("Include/", msg.replace("\\", "/"))

        ok, msg = self.exec_tool(
            {"tool": "list_mt5_files", "path": "", "recursive": "true", "ext": "mq5"}
        )
        self.assertTrue(ok)
        self.assertIn("pilot.mq5", msg)
        self.assertNotIn("my_lib.mqh", msg)

    def test_list_mt5_files_errors(self):
        ok, msg = self.exec_tool({"tool": "list_mt5_files", "path": "Missing"})
        self.assertFalse(ok)
        self.assertIn("پیدا نشد", msg)

        self.write_mql5("Experts\\A.mq5", "// a")
        ok, msg = self.exec_tool({"tool": "list_mt5_files", "path": "Experts\\A.mq5"})
        self.assertFalse(ok)
        self.assertIn("پوشه نیست", msg)

        ok, msg = self.exec_tool({"tool": "list_mt5_files", "path": ".."})
        self.assertFalse(ok)
        self.assertIn("داخل پوشهٔ MQL5", msg)

    def test_list_mt5_files_truncates_very_long_lists(self):
        for i in range(5):
            self.write_mql5("Experts\\EA%02d.mq5" % i, "// x")
        with mock.patch.object(editor, "MT5_MAX_LIST_FILES", 3):
            ok, msg = self.exec_tool({"tool": "list_mt5_files", "path": "Experts"})
        self.assertTrue(ok)
        self.assertIn("فهرست کامل نمایش داده نشد", msg)

    def test_read_mt5_file_handles_utf8_utf16_and_cp1256(self):
        self.write_mql5("Experts\\Utf8.mq5", "// متن فارسی")
        self.write_mql5("Experts\\Utf16.mq5", "// متن فارسی", encoding="utf-16-le")
        write_bytes(
            os.path.join(self.mql5, "Experts", "Cp1256.mq5"),
            "// متن فارسي".encode("cp1256"),
        )
        expected = {
            "Utf8.mq5": "متن فارسی",
            "Utf16.mq5": "متن فارسی",
            "Cp1256.mq5": "متن فارسي",
        }
        for name, text in expected.items():
            ok, msg = self.exec_tool(
                {"tool": "read_mt5_file", "path": "Experts\\" + name}
            )
            self.assertTrue(ok, name)
            self.assertIn(text, msg, name)

    def test_read_mt5_file_rejects_binary_outside_and_missing(self):
        write_bytes(os.path.join(self.mql5, "Experts", "A.ex5"), b"MZ\x00\x01")
        ok, msg = self.exec_tool({"tool": "read_mt5_file", "path": "Experts\\A.ex5"})
        self.assertFalse(ok)
        self.assertIn("متنی نیست", msg)

        ok, msg = self.exec_tool({"tool": "read_mt5_file", "path": "..\\x.mq5"})
        self.assertFalse(ok)
        self.assertIn("داخل پوشهٔ MQL5", msg)

        ok, msg = self.exec_tool({"tool": "read_mt5_file", "path": "Experts\\No.mq5"})
        self.assertFalse(ok)
        self.assertIn("پیدا نشد", msg)

    def test_read_mt5_file_clips_long_text_and_limits_size(self):
        self.write_mql5("Experts\\Long.mq5", "x" * 50)
        with mock.patch.object(editor, "MAX_READ_CHARS", 10):
            ok, msg = self.exec_tool({"tool": "read_mt5_file", "path": "Experts\\Long.mq5"})
        self.assertTrue(ok)
        self.assertIn("فقط بخش اول", msg)

        with mock.patch.object(editor, "MT5_READ_MAX_BYTES", 5):
            ok, msg = self.exec_tool({"tool": "read_mt5_file", "path": "Experts\\Long.mq5"})
        self.assertFalse(ok)
        self.assertIn("بزرگ", msg)

    def test_decode_and_encode_round_trip(self):
        for text, encoding in (
            ("سلام", "utf-8"),
            ("سلام", "utf-8-sig"),
            ("سلام", "utf-16-le"),
            ("سلام", "utf-16-be"),
            ("سلام", "cp1256"),
        ):
            raw = editor._mt5_encode_text(text, encoding)
            decoded, detected = editor._mt5_decode_bytes(raw)
            self.assertEqual(decoded, text, encoding)
            self.assertEqual(detected, encoding)

    def test_write_mt5_file_creates_new_file(self):
        ok, msg = self.exec_tool({
            "tool": "write_mt5_file",
            "path": "Experts\\Sub\\NewEA.mq5",
            "content": "// new\r\nint OnInit(){return(0);}\r\n",
        })
        self.assertTrue(ok)
        self.assertIn("فایل MQL5 نوشته شد", msg)
        path = os.path.join(self.mql5, "Experts", "Sub", "NewEA.mq5")
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"// new\r\nint OnInit(){return(0);}\r\n")
        # No backup for a brand new file, and no temp files left behind.
        self.assertFalse(os.path.isdir(editor.MT5_BACKUP_DIR))
        self.assertEqual(os.listdir(os.path.dirname(path)), ["NewEA.mq5"])

    def test_write_mt5_file_overwrites_with_backup(self):
        path = self.write_mql5("Experts\\OldEA.mq5", "// old content")
        ok, msg = self.exec_tool({
            "tool": "write_mt5_file",
            "path": "Experts\\OldEA.mq5",
            "content": "// new content",
        })
        self.assertTrue(ok)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"// new content")
        backups = os.listdir(editor.MT5_BACKUP_DIR)
        self.assertEqual(len(backups), 1)
        self.assertTrue(backups[0].endswith("OldEA.mq5"))
        with open(os.path.join(editor.MT5_BACKUP_DIR, backups[0]), "rb") as f:
            self.assertEqual(f.read(), b"// old content")
        self.assertIn("پشتیبان", msg)

    def test_write_mt5_file_rejections(self):
        ok, msg = self.exec_tool({
            "tool": "write_mt5_file", "path": "Experts\\A.mq5"
        })
        self.assertFalse(ok)
        self.assertIn("content", msg)

        ok, msg = self.exec_tool({
            "tool": "write_mt5_file", "path": "Experts\\A.txt", "content": "x"
        })
        self.assertFalse(ok)
        self.assertIn("mq5", msg)

        ok, msg = self.exec_tool({
            "tool": "write_mt5_file", "path": "..\\A.mq5", "content": "x"
        })
        self.assertFalse(ok)
        self.assertIn("داخل پوشهٔ MQL5", msg)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "A.mq5")))

        os.makedirs(os.path.join(self.mql5, "Experts", "Dir.mq5"))
        ok, msg = self.exec_tool({
            "tool": "write_mt5_file", "path": "Experts\\Dir.mq5", "content": "x"
        })
        self.assertFalse(ok)
        self.assertIn("پوشه", msg)

        with mock.patch.object(editor, "MAX_WRITE_CHARS", 5):
            ok, msg = self.exec_tool({
                "tool": "write_mt5_file", "path": "Experts\\Big.mq5", "content": "123456"
            })
        self.assertFalse(ok)
        self.assertIn("بیش از حد طولانی", msg)

    def test_write_mt5_file_reports_failure_and_keeps_old_file(self):
        path = self.write_mql5("Experts\\Keep.mq5", "// original")
        with mock.patch.object(editor.os, "replace", side_effect=OSError("disk full")):
            ok, msg = self.exec_tool({
                "tool": "write_mt5_file", "path": "Experts\\Keep.mq5", "content": "// broken"
            })
        self.assertFalse(ok)
        self.assertIn("ناموفق", msg)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"// original")
        leftovers = [
            name for name in os.listdir(os.path.dirname(path))
            if name.startswith(".mt5tmp_")
        ]
        self.assertEqual(leftovers, [])

    def test_edit_mt5_file_replaces_first_match_with_backup(self):
        path = self.write_mql5(
            "Experts\\EditEA.mq5",
            "int OnInit(){return(0);}\r\n// OnInit\r\n",
        )
        ok, msg = self.exec_tool({
            "tool": "edit_mt5_file",
            "path": "Experts\\EditEA.mq5",
            "old": "OnInit",
            "new": "OnTick",
        })
        self.assertTrue(ok)
        self.assertIn("ویرایش شد", msg)
        with open(path, "rb") as f:
            self.assertEqual(
                f.read().decode("utf-8"),
                "int OnTick(){return(0);}\r\n// OnInit\r\n",
            )
        self.assertEqual(len(os.listdir(editor.MT5_BACKUP_DIR)), 1)

    def test_edit_mt5_file_preserves_utf16_encoding_and_crlf(self):
        original = "// سلام\r\nint OnInit(){return(0);}\r\n"
        path = self.write_mql5("Experts\\Utf16EA.mq5", original, encoding="utf-16-le")
        ok, msg = self.exec_tool({
            "tool": "edit_mt5_file",
            "path": "Experts\\Utf16EA.mq5",
            "old": "OnInit",
            "new": "OnTick",
        })
        self.assertTrue(ok)
        with open(path, "rb") as f:
            raw = f.read()
        self.assertTrue(raw.startswith(b"\xff\xfe"))
        self.assertEqual(
            raw[2:].decode("utf-16-le"),
            original.replace("OnInit", "OnTick", 1),
        )
        backup = os.path.join(editor.MT5_BACKUP_DIR, os.listdir(editor.MT5_BACKUP_DIR)[0])
        with open(backup, "rb") as f:
            self.assertEqual(f.read(), utf16le_bom(original))

    def test_edit_mt5_file_errors(self):
        path = self.write_mql5("Experts\\E.mq5", "abc abc")
        cases = [
            ({"tool": "edit_mt5_file", "path": "Experts\\E.mq5", "old": "", "new": "x"}, "خالی"),
            ({"tool": "edit_mt5_file", "path": "Experts\\E.mq5", "old": "abc"}, "لازم است"),
            ({"tool": "edit_mt5_file", "path": "Experts\\E.mq5", "old": "zzz", "new": "x"}, "پیدا نشد"),
            ({"tool": "edit_mt5_file", "path": "Experts\\E.txt", "old": "a", "new": "b"}, "mq5"),
            ({"tool": "edit_mt5_file", "path": "Experts\\No.mq5", "old": "a", "new": "b"}, "پیدا نشد"),
            ({"tool": "edit_mt5_file", "path": "..\\E.mq5", "old": "a", "new": "b"}, "داخل پوشهٔ MQL5"),
        ]
        for call, expected in cases:
            ok, msg = self.exec_tool(call)
            self.assertFalse(ok, call)
            self.assertIn(expected, msg, call)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), b"abc abc")

    def test_tools_need_mql5_folder(self):
        cfg = dict(self.cfg, mql5_dir=os.path.join(self.tmp, "missing_mql5"))
        for call in (
            {"tool": "list_mt5_files"},
            {"tool": "read_mt5_file", "path": "Experts\\A.mq5"},
            {"tool": "write_mt5_file", "path": "Experts\\A.mq5", "content": "x"},
            {"tool": "edit_mt5_file", "path": "Experts\\A.mq5", "old": "a", "new": "b"},
        ):
            ok, msg = editor.execute_mt5_tool(call, config=cfg)
            self.assertFalse(ok, call)
            self.assertIn("پوشهٔ MQL5 پیدا نشد", msg, call)


class FakeProcessRunner:
    """Replaces editor._mt5_run_process and records how it was called."""

    def __init__(self, test, on_run=None, result=(0, False, False)):
        self.test = test
        self.calls = []
        self.on_run = on_run
        self.result = result

    def __call__(self, cmd, cwd, timeout, cancel=None, output_path=None):
        self.calls.append({
            "cmd": list(cmd),
            "cwd": cwd,
            "timeout": timeout,
            "cancel": cancel,
            "output_path": output_path,
        })
        if self.on_run is not None:
            self.on_run(self, cmd, cwd, output_path)
        return self.result


class Mt5CompileTests(Mt5TreeCase):
    def run_compile(self, call, runner, cancel=None):
        with mock.patch.object(editor, "_mt5_run_process", runner):
            return editor.execute_mt5_tool(call, cancel, config=self.cfg)

    def test_parse_compile_log(self):
        errors, warnings, lines, has_summary = editor._mt5_parse_compile_log(
            "C:\\x\\A.mq5 : information: compiling\n"
            "C:\\x\\A.mq5(12,5) : error 123 : undeclared identifier\n"
            "C:\\x\\A.mq5(20,1) : warning 43 : possible loss of data\n"
            "Result: 2 errors, 1 warning, 12 ms elapsed\n"
        )
        self.assertEqual((errors, warnings, has_summary), (2, 1, True))
        self.assertEqual(len(lines), 1)
        self.assertIn("undeclared identifier", lines[0])

        errors, warnings, lines, has_summary = editor._mt5_parse_compile_log(
            "A.mq5(1,1) : error 1 : bad\nB.mqh(2,2) : error 2 : worse\n"
        )
        self.assertEqual((errors, warnings, has_summary), (2, 0, False))
        self.assertEqual(len(lines), 2)

        errors, warnings, lines, has_summary = editor._mt5_parse_compile_log(
            "Result: 0 errors, 0 warnings, 5163 ms elapsed, cpu='X64 Regular'\n"
        )
        self.assertEqual((errors, warnings, lines, has_summary), (0, 0, [], True))

    def test_compile_success_creates_ex5_and_parses_utf16_log(self):
        src = self.write_mql5("Experts\\MyEA.mq5", "int OnInit(){return(0);}")

        def on_run(runner, cmd, cwd, output_path):
            log_path = [a for a in cmd if a.startswith("/log:")][0][len("/log:"):]
            write_bytes(
                log_path,
                utf16le_bom(
                    "C:\\x\\MyEA.mq5 : information: compiling\n"
                    "Result: 0 errors, 0 warnings, 42 ms elapsed, cpu='X64 Regular'\n"
                ),
            )
            write_bytes(os.path.splitext(src)[0] + ".ex5", b"compiled")

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_compile(
            {"tool": "compile_mql5", "path": "Experts\\MyEA.mq5"}, runner
        )
        self.assertTrue(ok, msg)
        self.assertIn("کامپایل موفق", msg)
        self.assertIn(".ex5", msg)
        self.assertEqual(len(runner.calls), 1)
        cmd = runner.calls[0]["cmd"]
        self.assertEqual(cmd[0], self.info["metaeditor"])
        self.assertIn("/compile:" + src, cmd)
        self.assertIn("/inc:" + self.mql5, cmd)
        log_arg = [a for a in cmd if a.startswith("/log:")][0]
        self.assertTrue(log_arg[len("/log:"):].startswith(editor.MT5_RUN_DIR))
        self.assertEqual(runner.calls[0]["timeout"], editor.MT5_DEFAULT_COMPILE_TIMEOUT)
        self.assertEqual(runner.calls[0]["cwd"], self.term)

    def test_compile_failure_reports_errors_and_missing_ex5(self):
        self.write_mql5("Experts\\BadEA.mq5", "int OnInit(){return(0);}")

        def on_run(runner, cmd, cwd, output_path):
            log_path = [a for a in cmd if a.startswith("/log:")][0][len("/log:"):]
            write_bytes(
                log_path,
                utf16le_bom(
                    "C:\\x\\BadEA.mq5(12,5) : error 123 : undeclared identifier 'x'\n"
                    "Result: 1 errors, 0 warnings, 5 ms elapsed\n"
                ),
            )

        runner = FakeProcessRunner(self, on_run, result=(1, False, False))
        ok, msg = self.run_compile(
            {"tool": "compile_mql5", "path": "Experts\\BadEA.mq5"}, runner
        )
        self.assertFalse(ok)
        self.assertIn("کامپایل ناموفق", msg)
        self.assertIn("undeclared identifier", msg)
        self.assertIn(".ex5", msg)
        self.assertIn("1", msg)

    def test_compile_zero_errors_but_no_ex5_is_failure(self):
        self.write_mql5("Experts\\NoOut.mq5", "int OnInit(){return(0);}")

        def on_run(runner, cmd, cwd, output_path):
            log_path = [a for a in cmd if a.startswith("/log:")][0][len("/log:"):]
            write_bytes(
                log_path,
                utf16le_bom("Result: 0 errors, 0 warnings, 1 ms elapsed\n"),
            )

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_compile(
            {"tool": "compile_mql5", "path": "Experts\\NoOut.mq5"}, runner
        )
        self.assertFalse(ok)
        self.assertIn("کامپایل ناموفق", msg)
        self.assertIn(".ex5", msg)

    def test_compile_summary_wins_over_nonzero_exit_code(self):
        src = self.write_mql5("Experts\\GoodEA.mq5", "int OnInit(){return(0);}")

        def on_run(runner, cmd, cwd, output_path):
            log_path = [a for a in cmd if a.startswith("/log:")][0][len("/log:"):]
            write_bytes(
                log_path,
                utf16le_bom("Result: 0 errors, 0 warnings, 5 ms elapsed\n"),
            )
            write_bytes(os.path.splitext(src)[0] + ".ex5", b"compiled")

        runner = FakeProcessRunner(self, on_run, result=(5, False, False))
        ok, msg = self.run_compile(
            {"tool": "compile_mql5", "path": "Experts\\GoodEA.mq5"}, runner
        )
        self.assertTrue(ok, msg)

    def test_compile_timeout_cancel_and_exception(self):
        self.write_mql5("Experts\\T.mq5", "x")
        call = {"tool": "compile_mql5", "path": "Experts\\T.mq5"}
        ok, msg = self.run_compile(call, FakeProcessRunner(self, result=(1, True, False)))
        self.assertFalse(ok)
        self.assertIn("مهلت کامپایل", msg)

        ok, msg = self.run_compile(call, FakeProcessRunner(self, result=(1, False, True)))
        self.assertFalse(ok)
        self.assertIn("لغو شد", msg)

        def boom(*a, **k):
            raise OSError("cannot start")

        ok, msg = self.run_compile(call, boom)
        self.assertFalse(ok)
        self.assertIn("اجرای MetaEditor ناموفق", msg)

    def test_compile_cancel_event_skips_running(self):
        self.write_mql5("Experts\\T.mq5", "x")
        cancel = threading.Event()
        cancel.set()
        runner = FakeProcessRunner(self)
        ok, msg = self.run_compile(
            {"tool": "compile_mql5", "path": "Experts\\T.mq5"}, runner, cancel
        )
        self.assertFalse(ok)
        self.assertIn("لغو شد", msg)
        self.assertEqual(runner.calls, [])

    def test_compile_timeout_is_limited(self):
        self.write_mql5("Experts\\T.mq5", "x")
        runner = FakeProcessRunner(self)
        with mock.patch.object(editor, "_mt5_run_process", runner):
            editor.execute_mt5_tool(
                {"tool": "compile_mql5", "path": "Experts\\T.mq5", "timeout": "0"},
                config=self.cfg,
            )
            editor.execute_mt5_tool(
                {"tool": "compile_mql5", "path": "Experts\\T.mq5", "timeout": "99999"},
                config=self.cfg,
            )
        self.assertEqual([c["timeout"] for c in runner.calls], [1, editor.MT5_MAX_COMPILE_TIMEOUT])

    def test_compile_rejections(self):
        self.write_mql5("Experts\\A.mqh", "x")
        self.write_mql5("Experts\\A.txt", "x")
        runner = FakeProcessRunner(self)
        for call, expected in (
            ({"tool": "compile_mql5", "path": "Experts\\A.mqh"}, "mq5"),
            ({"tool": "compile_mql5", "path": "Experts\\A.txt"}, "mq5"),
            ({"tool": "compile_mql5", "path": "Experts\\Missing.mq5"}, "پیدا نشد"),
            ({"tool": "compile_mql5", "path": "..\\A.mq5"}, "داخل پوشهٔ MQL5"),
            ({"tool": "compile_mql5", "path": ""}, "داده نشده"),
        ):
            ok, msg = self.run_compile(call, runner)
            self.assertFalse(ok, call)
            self.assertIn(expected, msg, call)
        self.assertEqual(runner.calls, [])

        no_editor = dict(self.info, metaeditor="")
        with mock.patch.object(editor, "_mt5_run_process", runner):
            ok, msg = editor._mt5_compile_file({"path": "Experts\\A.mqh"}, no_editor)
        self.assertFalse(ok)
        self.assertIn("MetaEditor64.exe پیدا نشد", msg)


class Mt5BacktestTests(Mt5TreeCase):
    def make_expert(self, name="MyEA", with_ex5=True):
        self.write_mql5("Experts\\%s.mq5" % name, "int OnInit(){return(0);}")
        if with_ex5:
            self.write_mql5("Experts\\%s.ex5" % name, "compiled")

    def run_backtest(self, call, runner, cfg=None, cancel=None):
        with mock.patch.object(editor, "_mt5_run_process", runner):
            return editor.execute_mt5_tool(call, cancel, config=cfg or self.cfg)

    def test_backtest_writes_ini_runs_terminal_and_reads_report(self):
        self.make_expert()

        def on_run(runner, cmd, cwd, output_path):
            ini_path = cmd[1][len("/config:"):]
            runner.ini_raw = read_bytes(ini_path)
            runner.ini_text = runner.ini_raw.decode("utf-8")
            report_name = [
                line.split("=", 1)[1]
                for line in runner.ini_text.splitlines()
                if line.startswith("Report=")
            ][0]
            write_bytes(
                os.path.join(self.data, report_name + ".htm"),
                (
                    "<html><body><table>"
                    "<tr><td>Total Net Profit:</td><td>123.45</td></tr>"
                    "<tr><td>Profit Factor:</td><td>1.50</td></tr>"
                    "<tr><td>Total Trades:</td><td>10</td></tr>"
                    "<tr><td>Balance Drawdown Maximal:</td><td>12.5</td></tr>"
                    "<tr><td>Sharpe Ratio:</td><td>0.91</td></tr>"
                    "</table></body></html>"
                ).encode("utf-8"),
            )

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_backtest(
            {
                "tool": "run_mt5_backtest",
                "expert": "Experts\\MyEA.mq5",
                "symbol": "EURUSD",
                "period": "H1",
                "from": "2025.01.01",
                "to": "2025.02.01",
                "deposit": "2500",
                "currency": "usd",
                "leverage": "200",
                "model": "4",
                "optimization": "0",
            },
            runner,
        )
        self.assertTrue(ok, msg)
        self.assertIn("گزارش:", msg)
        self.assertIn(".htm", msg)
        self.assertIn("Total Net Profit", msg)
        self.assertIn("123.45", msg)
        self.assertIn("Total Trades", msg)

        lines = runner.ini_text.splitlines()
        self.assertEqual(lines[0], "[Tester]")
        self.assertIn("Expert=MyEA", lines)
        self.assertIn("Symbol=EURUSD", lines)
        self.assertIn("Period=H1", lines)
        self.assertIn("Model=4", lines)
        self.assertIn("FromDate=2025.01.01", lines)
        self.assertIn("ToDate=2025.02.01", lines)
        self.assertIn("Deposit=2500", lines)
        self.assertIn("Currency=USD", lines)
        self.assertIn("Leverage=1:200", lines)
        self.assertIn("ExecutionMode=0", lines)
        self.assertIn("Optimization=0", lines)
        self.assertIn("OptimizationCriterion=0", lines)
        self.assertIn("ForwardMode=0", lines)
        self.assertIn("ReplaceReport=1", lines)
        self.assertIn("ShutdownTerminal=1", lines)
        self.assertIn("Visual=0", lines)
        report_lines = [l for l in lines if l.startswith("Report=")]
        self.assertEqual(len(report_lines), 1)
        self.assertTrue(report_lines[0].startswith("Report=mt5_bt_MyEA_"))
        self.assertIn(b"\r\n", runner.ini_raw)

        self.assertEqual(len(runner.calls), 1)
        call = runner.calls[0]
        self.assertEqual(call["cmd"][0], self.info["terminal"])
        self.assertTrue(call["cmd"][1].startswith("/config:"))
        ini_path = call["cmd"][1][len("/config:"):]
        self.assertTrue(ini_path.startswith(editor.MT5_RUN_DIR))
        self.assertTrue(os.path.isfile(ini_path))
        self.assertEqual(len(call["cmd"]), 2)
        self.assertEqual(call["timeout"], editor.MT5_DEFAULT_BACKTEST_TIMEOUT)
        self.assertEqual(call["cwd"], self.term)

    def test_backtest_defaults(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        today = editor.datetime.date.today()
        expected_from = (today - editor.datetime.timedelta(days=365)).strftime("%Y.%m.%d")
        ok, msg = self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "MyEA"}, runner
        )
        # No report was produced by the fake runner.
        self.assertFalse(ok)
        self.assertIn("گزارش ساخته نشد", msg)
        self.assertEqual(len(runner.calls), 1)
        ini_arg = runner.calls[0]["cmd"][1]
        ini_path = ini_arg[len("/config:"):]
        text = read_text(ini_path)
        self.assertIn("Expert=MyEA", text)
        self.assertIn("Symbol=EURUSD", text)
        self.assertIn("Period=H1", text)
        self.assertIn("Model=1", text)
        self.assertIn("FromDate=" + expected_from, text)
        self.assertIn("ToDate=" + today.strftime("%Y.%m.%d"), text)
        self.assertIn("Deposit=10000", text)
        self.assertIn("Currency=USD", text)
        self.assertIn("Leverage=1:100", text)
        self.assertIn("Optimization=0", text)

    def test_backtest_portable_adds_portable_flag(self):
        term, data, mql5 = self.make_tree(
            root=os.path.join(self.tmp, "portable_root"), portable=True
        )
        cfg = self.cfg_for(term, data)
        self.write_mql5("Experts\\P.mq5", "x")
        # Write to the portable tree's MQL5 folder.
        write_bytes(os.path.join(mql5, "Experts", "P.ex5"), b"compiled")
        runner = FakeProcessRunner(self)
        ok, msg = self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "P"}, runner, cfg=cfg
        )
        self.assertFalse(ok)  # fake runner creates no report
        self.assertEqual(runner.calls[0]["cmd"][2], "/portable")

    def test_backtest_report_found_with_xml_for_optimization(self):
        self.make_expert()

        def on_run(runner, cmd, cwd, output_path):
            report_name = "mt5_bt_MyEA_" + "00000000_00000"
            # Find the real report name from the INI file.
            ini_text = read_text(cmd[1][len("/config:"):])
            for line in ini_text.splitlines():
                if line.startswith("Report="):
                    report_name = line.split("=", 1)[1]
            write_bytes(
                os.path.join(self.data, report_name + ".xml"),
                b"<report><TotalNetProfit>10</TotalNetProfit></report>",
            )

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_backtest(
            {
                "tool": "run_mt5_backtest",
                "expert": "MyEA",
                "optimization": "1",
                "criterion": "2",
            },
            runner,
        )
        self.assertTrue(ok, msg)
        self.assertIn(".xml", msg)
        ini_text = read_text(runner.calls[0]["cmd"][1][len("/config:"):])
        self.assertIn("Optimization=1", ini_text)
        self.assertIn("OptimizationCriterion=2", ini_text)

    def test_backtest_requires_compiled_ex5(self):
        self.make_expert(with_ex5=False)
        runner = FakeProcessRunner(self)
        ok, msg = self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "MyEA"}, runner
        )
        self.assertFalse(ok)
        self.assertIn("compile_mql5", msg)
        self.assertIn(".ex5", msg)
        self.assertEqual(runner.calls, [])

    def test_backtest_validation_errors_do_not_launch_terminal(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        base = {"tool": "run_mt5_backtest", "expert": "MyEA"}
        cases = [
            ({"symbol": "EUR=USD"}, "symbol"),
            ({"symbol": "A" * 60}, "symbol"),
            ({"period": "M7"}, "period"),
            ({"from": "2025-13-01", "to": "2025.12.01"}, "تاریخ"),
            ({"from": "2025.02.30", "to": "2025.03.01"}, "تاریخ"),
            ({"from": "2025.03.01", "to": "2025.03.01"}, "قبل"),
            ({"from": "2025.04.01", "to": "2025.03.01"}, "قبل"),
            ({"deposit": "abc"}, "سپرده"),
            ({"deposit": "0"}, "سپرده"),
            ({"deposit": "-5"}, "سپرده"),
            ({"currency": "U$"}, "واحد پول"),
            ({"leverage": "1:0"}, "اهرم"),
            ({"leverage": "2:100"}, "اهرم"),
            ({"leverage": "abc"}, "اهرم"),
            ({"model": "9"}, "مدل"),
            ({"optimization": "5"}, "optimization"),
            ({"criterion": "9"}, "معیار"),
            ({"expert": ""}, "expert"),
            ({"expert": "..\\outside.mq5"}, "داخل پوشهٔ MQL5\\Experts"),
        ]
        for extra, expected in cases:
            call = dict(base)
            call.update(extra)
            ok, msg = self.run_backtest(call, runner)
            self.assertFalse(ok, extra)
            self.assertIn(expected, msg, extra)
        self.assertEqual(runner.calls, [])

    def test_backtest_date_and_number_formats_are_normalized(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        ok, msg = self.run_backtest(
            {
                "tool": "run_mt5_backtest",
                "expert": "MyEA",
                "from": "2025/1/5",
                "to": "2025-2-9",
                "deposit": "1,250.55",
                "leverage": "1:500",
                "currency": "eur",
            },
            runner,
        )
        self.assertFalse(ok)  # no report
        ini_text = read_text(runner.calls[0]["cmd"][1][len("/config:"):])
        self.assertIn("FromDate=2025.01.05", ini_text)
        self.assertIn("ToDate=2025.02.09", ini_text)
        self.assertIn("Deposit=1250.55", ini_text)
        self.assertIn("Leverage=1:500", ini_text)
        self.assertIn("Currency=EUR", ini_text)

    def test_backtest_timeout_cancel_and_exception(self):
        self.make_expert()
        call = {"tool": "run_mt5_backtest", "expert": "MyEA"}
        runner = FakeProcessRunner(self, result=(1, True, False))
        ok, msg = self.run_backtest(call, runner)
        self.assertFalse(ok)
        self.assertIn("مهلت بک‌تست", msg)

        runner = FakeProcessRunner(self, result=(1, False, True))
        ok, msg = self.run_backtest(call, runner)
        self.assertFalse(ok)
        self.assertIn("لغو شد", msg)

        def boom(*a, **k):
            raise OSError("cannot start")

        ok, msg = self.run_backtest(call, boom)
        self.assertFalse(ok)
        self.assertIn("اجرای بک‌تست", msg)

    def test_backtest_timeout_is_limited(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "MyEA", "timeout": "0"}, runner
        )
        self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "MyEA", "timeout": "99999"}, runner
        )
        self.assertEqual(
            [c["timeout"] for c in runner.calls],
            [1, editor.MT5_MAX_BACKTEST_TIMEOUT],
        )
        # The generated INI is valid for the terminal.
        self.assertIn("/config:", runner.calls[0]["cmd"][1])

    def test_backtest_missing_terminal_or_data_folder(self):
        self.make_expert()
        call = {"tool": "run_mt5_backtest", "expert": "MyEA"}
        runner = FakeProcessRunner(self)
        ok, msg = editor._mt5_run_backtest(
            call, dict(self.info, terminal=""), threading.Event()
        )
        self.assertFalse(ok)
        self.assertIn("terminal64.exe پیدا نشد", msg)

        ok, msg = editor._mt5_run_backtest(
            call,
            dict(self.info, data_dir=os.path.join(self.tmp, "no_data")),
            threading.Event(),
        )
        self.assertFalse(ok)
        self.assertIn("پوشهٔ داده", msg)
        self.assertEqual(runner.calls, [])

    def test_backtest_with_set_and_inputs_writes_ini_and_conclusion(self):
        self.make_expert()
        self.write_mql5(
            "Profiles\\Tester\\preset.set",
            "buyActive=true||false||0||true||N\n",
            encoding="utf-16-le",
        )

        def on_run(runner, cmd, cwd, output_path):
            ini_text = read_text(cmd[1][len("/config:"):])
            report_name = [
                line.split("=", 1)[1]
                for line in ini_text.splitlines()
                if line.startswith("Report=")
            ][0]
            write_bytes(
                os.path.join(self.data, report_name + ".htm"),
                (
                    "<html><body>Total Net Profit: 4 322.27<br>"
                    "Profit Factor: 2.64<br>Total Trades: 36<br>"
                    "Balance Drawdown Maximal: 732.55 (7.03%)<br>"
                    "Profit Trades (% of total): 24 (66.67%)</body></html>"
                ).encode("utf-8"),
            )

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_backtest(
            {
                "tool": "run_mt5_backtest",
                "expert": "MyEA",
                "set": "preset",
                "inputs": {"buyActive": False, "tradeMagic": 123},
            },
            runner,
        )
        self.assertTrue(ok, msg)
        ini_text = read_text(runner.calls[0]["cmd"][1][len("/config:"):])
        lines = ini_text.splitlines()
        self.assertIn("ExpertParameters=preset.set", lines)
        self.assertIn("[TesterInputs]", lines)
        self.assertIn("buyActive=false", lines)
        self.assertIn("tradeMagic=123", lines)
        self.assertLess(lines.index("[TesterInputs]"), lines.index("buyActive=false"))
        self.assertIn("ست استفاده‌شده: preset.set", msg)
        self.assertIn("buyActive", msg)
        self.assertIn("نتیجه‌گیری:", msg)
        self.assertIn("سود خالص مثبت", msg)
        self.assertIn("7.03%", msg)

    def test_backtest_inputs_accept_json_string(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        ok, _msg = self.run_backtest(
            {
                "tool": "run_mt5_backtest",
                "expert": "MyEA",
                "inputs": '{"buyActive": false, "note": "x"}',
            },
            runner,
        )
        self.assertFalse(ok)  # no report from the fake runner
        ini_text = read_text(runner.calls[0]["cmd"][1][len("/config:"):])
        self.assertIn("buyActive=false", ini_text)
        self.assertIn("note=x", ini_text)

    def test_backtest_set_and_inputs_validation(self):
        self.make_expert()
        self.write_mql5("Profiles\\Tester\\notes.txt", "x")
        runner = FakeProcessRunner(self)
        base = {"tool": "run_mt5_backtest", "expert": "MyEA"}
        cases = [
            ({"set": "missing"}, "فایل ست پیدا نشد"),
            ({"set": "..\\..\\evil.set"}, "داخل پوشهٔ MQL5\\Profiles\\Tester"),
            ({"set": "notes.txt"}, "پسوند .set"),
            ({"inputs": {"bad name": 1}}, "نام ورودی"),
            ({"inputs": {"x": "a\nb"}}, "مقدار ورودی"),
            ({"inputs": "not json"}, "آبجکت JSON"),
        ]
        for extra, expected in cases:
            call = dict(base)
            call.update(extra)
            ok, msg = self.run_backtest(call, runner)
            self.assertFalse(ok, extra)
            self.assertIn(expected, msg, extra)
        self.assertEqual(runner.calls, [])

    def test_backtest_refuses_when_terminal_is_running(self):
        self.make_expert()
        runner = FakeProcessRunner(self)
        with mock.patch.object(
            editor, "_mt5_running_terminal_paths",
            return_value=[self.info["terminal"]],
        ):
            ok, msg = self.run_backtest(
                {"tool": "run_mt5_backtest", "expert": "MyEA"}, runner
            )
        self.assertFalse(ok)
        self.assertIn("الان باز است", msg)
        self.assertEqual(runner.calls, [])

    def test_backtest_finds_report_in_tester_profile_folder(self):
        self.make_expert()

        def on_run(runner, cmd, cwd, output_path):
            ini_text = read_text(cmd[1][len("/config:"):])
            report_name = [
                line.split("=", 1)[1]
                for line in ini_text.splitlines()
                if line.startswith("Report=")
            ][0]
            folder = os.path.join(self.mql5, "Profiles", "Tester")
            os.makedirs(folder, exist_ok=True)
            write_bytes(
                os.path.join(folder, report_name + ".htm"),
                "<html><body>Total Net Profit: 10<br>Total Trades: 2</body></html>".encode("utf-8"),
            )

        runner = FakeProcessRunner(self, on_run)
        ok, msg = self.run_backtest(
            {"tool": "run_mt5_backtest", "expert": "MyEA"}, runner
        )
        self.assertTrue(ok, msg)
        self.assertIn(os.path.join("Profiles", "Tester"), msg)

    def test_find_report_prefers_expected_format(self):
        with open(os.path.join(self.data, "r1.htm"), "w", encoding="utf-8") as f:
            f.write("htm")
        with open(os.path.join(self.data, "r1.html"), "w", encoding="utf-8") as f:
            f.write("html")
        with open(os.path.join(self.data, "r1.xml"), "w", encoding="utf-8") as f:
            f.write("xml")
        self.assertTrue(editor._mt5_find_report(self.data, "r1", False).endswith("r1.htm"))
        self.assertTrue(editor._mt5_find_report(self.data, "r1", True).endswith("r1.xml"))
        os.remove(os.path.join(self.data, "r1.htm"))
        self.assertTrue(editor._mt5_find_report(self.data, "r1", False).endswith("r1.html"))
        self.assertEqual(editor._mt5_find_report(self.data, "missing", False), "")

    def test_report_summary_handles_plain_html_and_missing_file(self):
        report = os.path.join(self.data, "summary.htm")
        with open(report, "w", encoding="utf-8") as f:
            f.write(
                "<html><body>Total Net Profit: 1 234.50&nbsp;USD<br>"
                "Profit Factor: 1.50<br>Total Trades: 42<br>"
                "Balance Drawdown Maximal: 12.5%<br>Sharpe Ratio: 0.91</body></html>"
            )
        summary = editor._mt5_report_summary(report)
        joined = "\n".join(summary)
        self.assertIn("Total Net Profit: 1 234.50", joined)
        self.assertIn("Profit Factor: 1.50", joined)
        self.assertIn("Total Trades: 42", joined)
        self.assertIn("Balance Drawdown Maximal: 12.5", joined)
        self.assertIn("Sharpe Ratio: 0.91", joined)
        self.assertEqual(
            editor._mt5_report_summary(os.path.join(self.data, "nope.htm")), []
        )

    def test_report_conclusion_for_profitable_and_zero_trade_reports(self):
        report = os.path.join(self.data, "good.htm")
        with open(report, "w", encoding="utf-8") as f:
            f.write(
                "<html><body>Total Net Profit: 4 322.27<br>"
                "Profit Factor: 2.64<br>Total Trades: 36<br>"
                "Balance Drawdown Maximal: 732.55 (7.03%)</body></html>"
            )
        conclusion = "\n".join(editor._mt5_report_conclusion(report))
        self.assertIn("سود خالص مثبت", conclusion)
        self.assertIn("36 معامله", conclusion)
        self.assertIn("7.03%", conclusion)
        self.assertNotIn("هیچ معامله‌ای", conclusion)

        empty = os.path.join(self.data, "empty.htm")
        with open(empty, "w", encoding="utf-8") as f:
            f.write(
                "<html><body>Total Net Profit: 0<br>"
                "Profit Factor: 0<br>Total Trades: 0<br>"
                "Balance Drawdown Maximal: 0.00 (0.00%)</body></html>"
            )
        empty_conclusion = "\n".join(editor._mt5_report_conclusion(empty))
        self.assertIn("هیچ معامله‌ای انجام نشد", empty_conclusion)
        self.assertEqual(
            editor._mt5_report_conclusion(os.path.join(self.data, "nope.htm")), []
        )


class Mt5OpenTests(Mt5TreeCase):
    def test_open_mt5_launches_terminal_detached(self):
        launched = []
        with mock.patch.object(
            editor, "_mt5_launch_detached",
            side_effect=lambda argv, cwd=None: launched.append((list(argv), cwd)),
        ):
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_mt5"}, config=self.cfg
            )
        self.assertTrue(ok, msg)
        self.assertIn("MetaTrader 5 باز شد", msg)
        self.assertEqual(launched, [([self.info["terminal"]], self.term)])

    def test_open_mt5_portable_adds_portable_flag(self):
        term, data, mql5 = self.make_tree(
            root=os.path.join(self.tmp, "portable_open"), portable=True
        )
        launched = []
        with mock.patch.object(
            editor, "_mt5_launch_detached",
            side_effect=lambda argv, cwd=None: launched.append((list(argv), cwd)),
        ):
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_mt5"}, config=self.cfg_for(term, data)
            )
        self.assertTrue(ok, msg)
        self.assertEqual(launched[0][0], [os.path.join(term, "terminal64.exe"), "/portable"])

    def test_open_mt5_without_terminal_is_an_error(self):
        empty_info = {
            "found": False,
            "source": "",
            "terminal_dir": "",
            "terminal": "",
            "metaeditor": "",
            "tester": "",
            "data_dir": "",
            "mql5_dir": "",
            "mql5_ok": False,
            "portable": False,
        }
        with mock.patch.object(editor, "detect_mt5", return_value=empty_info):
            with mock.patch.object(editor, "_mt5_launch_detached") as launch:
                ok, msg = editor.execute_mt5_tool({"tool": "open_mt5"}, config={})
        self.assertFalse(ok)
        self.assertIn("پیدا نشد", msg)
        launch.assert_not_called()

    def test_open_mt5_launch_exception_is_reported(self):
        with mock.patch.object(
            editor, "_mt5_launch_detached", side_effect=OSError("blocked")
        ):
            ok, msg = editor.execute_mt5_tool({"tool": "open_mt5"}, config=self.cfg)
        self.assertFalse(ok)
        self.assertIn("ناموفق", msg)

    def test_open_metaeditor_without_and_with_file(self):
        launched = []
        with mock.patch.object(
            editor, "_mt5_launch_detached",
            side_effect=lambda argv, cwd=None: launched.append(list(argv)),
        ):
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor"}, config=self.cfg
            )
            self.assertTrue(ok, msg)
            self.assertEqual(launched[-1], [self.info["metaeditor"]])

            src = self.write_mql5("Experts\\MyEA.mq5", "x")
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor", "path": "Experts\\MyEA.mq5"},
                config=self.cfg,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(launched[-1], [self.info["metaeditor"], src])

            header = self.write_mql5("Include\\Lib.mqh", "x")
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor", "path": "Include\\Lib.mqh"},
                config=self.cfg,
            )
            self.assertTrue(ok, msg)
            self.assertEqual(launched[-1], [self.info["metaeditor"], header])

    def test_open_metaeditor_rejects_bad_paths(self):
        with mock.patch.object(editor, "_mt5_launch_detached") as launch:
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor", "path": "Experts\\Missing.mq5"},
                config=self.cfg,
            )
            self.assertFalse(ok)
            self.assertIn("پیدا نشد", msg)

            self.write_mql5("Experts\\notes.txt", "x")
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor", "path": "Experts\\notes.txt"},
                config=self.cfg,
            )
            self.assertFalse(ok)
            self.assertIn("mq5", msg)

            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_metaeditor", "path": "..\\x.mq5"},
                config=self.cfg,
            )
            self.assertFalse(ok)
            self.assertIn("داخل پوشهٔ MQL5", msg)
            launch.assert_not_called()

    def test_open_metaeditor_missing_editor(self):
        info = dict(self.info, metaeditor="")
        with mock.patch.object(editor, "detect_mt5", return_value=info):
            with mock.patch.object(editor, "_mt5_launch_detached") as launch:
                ok, msg = editor.execute_mt5_tool(
                    {"tool": "open_metaeditor"}, config={}
                )
        self.assertFalse(ok)
        self.assertIn("MetaEditor64.exe پیدا نشد", msg)
        launch.assert_not_called()

    def test_status_tool_and_unknown_tool(self):
        ok, msg = editor.execute_mt5_tool({"tool": "mt5_status"}, config=self.cfg)
        self.assertTrue(ok)
        self.assertIn(self.term, msg)

        cancel = threading.Event()
        cancel.set()
        # mt5_status is read-only and still answers after Stop was pressed.
        ok, msg = editor.execute_mt5_tool(
            {"tool": "mt5_status"}, cancel, config=self.cfg
        )
        self.assertTrue(ok)

        ok, msg = editor.execute_mt5_tool(
            {"tool": "write_mt5_file", "path": "Experts\\A.mq5", "content": "x"},
            cancel,
            config=self.cfg,
        )
        self.assertFalse(ok)
        self.assertIn("لغو شد", msg)

        ok, msg = editor.execute_mt5_tool({"tool": "nope"}, config=self.cfg)
        self.assertFalse(ok)
        self.assertIn("ناشناخته", msg)

    def test_unexpected_exception_is_returned_as_error(self):
        with mock.patch.object(editor, "detect_mt5", side_effect=RuntimeError("boom")):
            ok, msg = editor.execute_mt5_tool({"tool": "mt5_status"}, config=self.cfg)
        self.assertFalse(ok)
        self.assertIn("boom", msg)

    def test_launch_detached_uses_popen_without_waiting(self):
        with mock.patch.object(editor.subprocess, "Popen") as popen:
            editor._mt5_launch_detached(["C:\\MT5\\terminal64.exe"], cwd="C:\\MT5")
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0], ["C:\\MT5\\terminal64.exe"])
        self.assertEqual(kwargs["cwd"], "C:\\MT5")
        self.assertNotIn("shell", kwargs)
        self.assertTrue(kwargs.get("stdin") is editor.subprocess.DEVNULL)


class Mt5ProcessHelperTests(Mt5TreeCase):
    def test_real_child_exit_code_and_output_file(self):
        out_path = os.path.join(self.tmp, "nested", "child.log")
        code, timed_out, cancelled = editor._mt5_run_process(
            [sys.executable, "-c", "import sys; print('hello child'); sys.exit(3)"],
            self.tmp,
            30,
            None,
            out_path,
        )
        self.assertEqual(code, 3)
        self.assertFalse(timed_out)
        self.assertFalse(cancelled)
        with open(out_path, "rb") as f:
            self.assertIn(b"hello child", f.read())

    def test_timeout_terminates_the_child(self):
        started = time.monotonic()
        code, timed_out, cancelled = editor._mt5_run_process(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            self.tmp,
            1,
        )
        self.assertTrue(timed_out)
        self.assertFalse(cancelled)
        self.assertLess(time.monotonic() - started, 15)

    def test_cancel_event_terminates_the_child(self):
        cancel = threading.Event()

        def stop_later():
            time.sleep(0.4)
            cancel.set()

        threading.Thread(target=stop_later, daemon=True).start()
        code, timed_out, cancelled = editor._mt5_run_process(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            self.tmp,
            30,
            cancel,
        )
        self.assertTrue(cancelled)
        self.assertFalse(timed_out)

    def test_missing_program_raises(self):
        with self.assertRaises(Exception):
            editor._mt5_run_process(
                [os.path.join(self.tmp, "does_not_exist.exe")], self.tmp, 5
            )


class Mt5ApprovalAndHandleToolTests(unittest.TestCase):
    class Root:
        def after(self, delay, fn):
            fn()

    def make_app(self, approve=True, access=True):
        patcher = mock.patch.object(editor, "detect_mt5_versions", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)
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
        app._set_activity = lambda *a, **k: None
        app._add_history = lambda role, content: app.history_added.append((role, content))
        app.asked_access = []
        app.asked_approval = []
        app._ensure_access = (
            lambda kind, cancel=None: app.asked_access.append((kind, cancel)) or access
        )
        app._ask_approval = (
            lambda tool, path, call, cancel:
            app.asked_approval.append((tool, path)) or approve
        )
        return app

    def run_tool(self, app, call, cancel=None):
        cancel = cancel or threading.Event()
        with mock.patch.object(
            editor, "execute_mt5_tool", return_value=(True, "نتیجهٔ MT5")
        ) as execute:
            result = app._handle_tool(call, cancel)
        return result, execute

    def test_mt5_tools_are_registered_everywhere(self):
        for name in editor.MT5_TOOLS:
            self.assertIn(name, editor.TOOL_LABELS)
            self.assertIn(name, editor.TOOL_NAMES)
            self.assertIn(name, editor.ARG_NAME)
            self.assertIn(name, editor._ONLINE_TOOL_DEFS)
        for name in editor.MT5_ACTION_TOOLS:
            self.assertIn(name, editor.MT5_TOOLS)
        self.assertNotIn("mt5_status", editor.MT5_ACTION_TOOLS)
        self.assertNotIn("list_mt5_files", editor.MT5_ACTION_TOOLS)
        self.assertNotIn("read_mt5_file", editor.MT5_ACTION_TOOLS)

    def test_mt5_status_runs_without_approval_and_shows_mt5_chat_role(self):
        app = self.make_app()
        result, execute = self.run_tool(app, {"tool": "mt5_status"})
        self.assertEqual(result, "نتیجهٔ MT5")
        self.assertEqual(app.asked_approval, [])
        execute.assert_called_once()
        self.assertEqual(app.chats[0][0], "متاتریدر")
        self.assertEqual(len(app.chats), 1)
        self.assertEqual(app.steps[0][1], "done")

    def test_read_only_mt5_tools_do_not_ask_approval(self):
        for call in (
            {"tool": "list_mt5_files", "path": "Experts"},
            {"tool": "read_mt5_file", "path": "Experts\\A.mq5"},
        ):
            app = self.make_app()
            result, execute = self.run_tool(app, call)
            self.assertEqual(result, "نتیجهٔ MT5")
            self.assertEqual(app.asked_approval, [], call)
            execute.assert_called_once_with(call, mock.ANY)
            self.assertEqual(app.chats[0][0], "متاتریدر")

    def test_action_tools_ask_approval_and_run_when_allowed(self):
        cases = [
            ({"tool": "open_mt5"}, editor.TOOL_LABELS["open_mt5"]),
            ({"tool": "open_metaeditor", "path": "Experts\\A.mq5"}, "Experts\\A.mq5"),
            (
                {"tool": "write_mt5_file", "path": "Experts\\A.mq5", "content": "x"},
                "Experts\\A.mq5",
            ),
            (
                {
                    "tool": "edit_mt5_file",
                    "path": "Experts\\A.mq5",
                    "old": "a",
                    "new": "b",
                },
                "Experts\\A.mq5",
            ),
            ({"tool": "compile_mql5", "path": "Experts\\A.mq5"}, "Experts\\A.mq5"),
            (
                {"tool": "run_mt5_backtest", "expert": "MyEA"},
                "MyEA",
            ),
        ]
        for call, expected_target in cases:
            app = self.make_app(approve=True)
            result, execute = self.run_tool(app, call)
            self.assertEqual(result, "نتیجهٔ MT5", call)
            self.assertEqual(
                app.asked_approval, [(call["tool"], expected_target)], call
            )
            execute.assert_called_once_with(call, mock.ANY)

        # An explicit path wins over the label for open_mt5-like tools.
        app = self.make_app(approve=True)
        self.run_tool(app, {"tool": "open_mt5", "path": "extra"})
        self.assertEqual(app.asked_approval, [("open_mt5", "extra")])

    def test_action_tool_denied_by_user_does_not_run(self):
        for tool, extra in (
            ("open_mt5", {}),
            ("open_metaeditor", {"path": "Experts\\A.mq5"}),
            ("write_mt5_file", {"path": "Experts\\A.mq5", "content": "x"}),
            ("edit_mt5_file", {"path": "Experts\\A.mq5", "old": "a", "new": "b"}),
            ("compile_mql5", {"path": "Experts\\A.mq5"}),
            ("run_mt5_backtest", {"expert": "MyEA"}),
        ):
            call = {"tool": tool}
            call.update(extra)
            app = self.make_app(approve=False)
            result, execute = self.run_tool(app, call)
            self.assertTrue(result.startswith("[خطا"), result)
            self.assertIn("کاربر اجازه نداد", result)
            self.assertEqual(len(app.asked_approval), 1, tool)
            execute.assert_not_called()
            self.assertEqual(app.steps[0][1], "error")

    def test_action_tool_denied_with_cancel_reports_stopped(self):
        app = self.make_app(approve=False)
        cancel = threading.Event()
        cancel.set()
        call = {"tool": "write_mt5_file", "path": "Experts\\A.mq5", "content": "x"}
        result, execute = self.run_tool(app, call, cancel)
        self.assertIn("عملیات متوقف شد", result)
        execute.assert_not_called()

    def test_file_access_gate_blocks_all_mt5_tools(self):
        app = self.make_app(access=False)
        result, execute = self.run_tool(app, {"tool": "mt5_status"})
        self.assertTrue(result.startswith("[خطا"))
        self.assertIn("دسترسی به فایل", result)
        execute.assert_not_called()
        self.assertEqual(app.asked_approval, [])
        self.assertEqual(app.asked_access[0][0], "file")

    def test_approval_detail_for_mt5_tools(self):
        self.assertIn("MetaTrader 5", editor.approval_detail("open_mt5", "", {}))
        detail = editor.approval_detail("open_metaeditor", "", {"path": "Experts\\A.mq5"})
        self.assertIn("MetaEditor", detail)
        self.assertIn("Experts\\A.mq5", detail)

        detail = editor.approval_detail(
            "write_mt5_file", "Experts\\A.mq5", {"content": "int x = 1;"}
        )
        self.assertIn("حجم محتوا", detail)
        self.assertIn("int x = 1;", detail)

        detail = editor.approval_detail(
            "edit_mt5_file",
            "Experts\\A.mq5",
            {"old": "old line", "new": "new line"},
        )
        self.assertIn("old line", detail)
        self.assertIn("new line", detail)

        detail = editor.approval_detail(
            "compile_mql5", "Experts\\A.mq5", {"path": "Experts\\A.mq5", "timeout": "30"}
        )
        self.assertIn("MetaEditor64.exe", detail)
        self.assertIn("Experts\\A.mq5", detail)
        self.assertIn("30", detail)

        detail = editor.approval_detail(
            "run_mt5_backtest",
            "MyEA",
            {"expert": "MyEA", "symbol": "XAUUSD", "period": "M15", "timeout": "120"},
        )
        self.assertIn("MyEA", detail)
        self.assertIn("XAUUSD", detail)
        self.assertIn("M15", detail)
        self.assertIn("120", detail)

    def test_ask_approval_dialog_title_and_access_toggle(self):
        asked = []
        old = editor.messagebox.askyesno
        editor.messagebox.askyesno = (
            lambda title, text, **k: asked.append((title, text)) or True
        )
        self.addCleanup(lambda: setattr(editor.messagebox, "askyesno", old))

        app = self.make_app()
        call = {"tool": "compile_mql5", "path": "Experts\\A.mq5"}
        app._ask_approval = editor.EditorApp._ask_approval.__get__(app, type(app))
        self.assertTrue(app._ask_approval("compile_mql5", "Experts\\A.mq5", call, threading.Event()))
        self.assertEqual(len(asked), 1)
        self.assertIn("MetaTrader 5", asked[0][0])
        self.assertIn("Experts\\A.mq5", asked[0][1])

        # Turning file access on is the standing permission: no more dialogs.
        asked.clear()
        app.file_access_var = FakeVar(True)
        self.assertTrue(app._ask_approval("compile_mql5", "Experts\\A.mq5", call, threading.Event()))
        self.assertEqual(asked, [])

        # Denied when the dialog returns no.
        editor.messagebox.askyesno = (
            lambda title, text, **k: asked.append((title, text)) or False
        )
        app.file_access_var = FakeVar(False)
        self.assertFalse(app._ask_approval("compile_mql5", "Experts\\A.mq5", call, threading.Event()))
        self.assertEqual(len(asked), 1)

        # A cancelled task never asks.
        asked.clear()
        cancel = threading.Event()
        cancel.set()
        self.assertFalse(app._ask_approval("compile_mql5", "Experts\\A.mq5", call, cancel))
        self.assertEqual(asked, [])


class Mt5FolderSetupTests(Mt5TreeCase):
    class Root:
        def after(self, delay, fn):
            fn()

    def make_app(self):
        app = editor.EditorApp.__new__(editor.EditorApp)
        app.root = self.Root()
        app._web_data_seen = False
        app.file_access_var = FakeVar(True)
        app.web_access_var = FakeVar(False)
        app.internet_var = FakeVar(False)
        app.work_dir = lambda: editor.BASE_DIR
        app.append_chat = lambda role, text: None
        app.append_step = lambda text, status: None
        app._show_tool_activity = lambda *a, **k: None
        app._set_activity = lambda *a, **k: None
        app._ask_approval = lambda *a, **k: True
        app._ask_user_question = (
            lambda question, cancel=None, options=None: None
        )
        return app

    def test_config_from_install_folder_and_terminal_exe(self):
        cfg, err = editor.mt5_config_from_folder(self.term)
        self.assertIsNone(err)
        self.assertEqual(cfg["terminal_dir"], self.term)
        cfg, err = editor.mt5_config_from_folder(
            os.path.join(self.term, "terminal64.exe")
        )
        self.assertIsNone(err)
        self.assertEqual(cfg["terminal_dir"], self.term)

    def test_config_from_wrong_folder_is_an_error(self):
        wrong = os.path.join(self.tmp, "empty")
        os.makedirs(wrong)
        cfg, err = editor.mt5_config_from_folder(wrong)
        self.assertIsNone(cfg)
        self.assertIn("terminal64.exe", err)

    def test_open_mt5_with_path_saves_setting_and_launches(self):
        new_term, _, _ = self.make_tree(
            root=os.path.join(self.tmp, "new"), name="NewMT5"
        )
        launched = []
        with mock.patch.object(
            editor,
            "_mt5_launch_detached",
            side_effect=lambda argv, cwd=None: launched.append(list(argv)),
        ):
            ok, msg = editor.execute_mt5_tool(
                {"tool": "open_mt5", "path": new_term}
            )
        self.assertTrue(ok, msg)
        self.assertEqual(editor.load_mt5_config()["terminal_dir"], new_term)
        self.assertEqual(
            launched[0][0], os.path.join(new_term, "terminal64.exe")
        )

    def test_open_mt5_asks_folder_when_missing_and_retries(self):
        new_term, _, _ = self.make_tree(
            root=os.path.join(self.tmp, "ask"), name="AskedMT5"
        )
        app = self.make_app()
        asked = []
        app._ask_mt5_folder = lambda cancel: asked.append(1) or new_term
        launched = []
        real_detect = editor.detect_mt5

        def detect(config=None):
            return real_detect(
                config=editor.load_mt5_config() if config is None else config,
                env={}, appdata_dir="", origins_dir="", search_dirs=[],
            )

        with mock.patch.object(editor, "detect_mt5_versions", return_value=[]):
            with mock.patch.object(editor, "detect_mt5", side_effect=detect):
                with mock.patch.object(
                    editor,
                    "_mt5_launch_detached",
                    side_effect=lambda argv, cwd=None: launched.append(list(argv)),
                ):
                    result = app._handle_tool(
                        {"tool": "open_mt5"}, threading.Event()
                    )
        self.assertIn("MetaTrader 5 باز شد", result)
        self.assertEqual(asked, [1])
        self.assertEqual(editor.load_mt5_config()["terminal_dir"], new_term)
        self.assertEqual(
            launched[0][0], os.path.join(new_term, "terminal64.exe")
        )

    def test_detect_mt5_versions_finds_all_install_folders(self):
        term1 = self.term
        term2, _, _ = self.make_tree(root=os.path.join(self.tmp, "v2"), name="MT5v2")
        versions = editor.detect_mt5_versions(
            config={"terminal_dir": term1},
            env={"MT5_TERMINAL_DIR": term2},
            appdata_dir="", origins_dir="", search_dirs=[],
        )
        self.assertEqual(
            [editor._mt5_path_key(v) for v in versions],
            [editor._mt5_path_key(term1), editor._mt5_path_key(term2)],
        )
        # The same folder in config and environment is listed once.
        versions = editor.detect_mt5_versions(
            config={"terminal_dir": term1},
            env={"MT5_TERMINAL_DIR": term1},
            appdata_dir="", origins_dir="", search_dirs=[],
        )
        self.assertEqual(len(versions), 1)

    def test_open_mt5_asks_when_several_versions_and_launches_chosen(self):
        term1 = self.term
        term2, _, _ = self.make_tree(root=os.path.join(self.tmp, "v2"), name="MT5v2")
        app = self.make_app()
        asked = []

        def fake_ask(question, cancel, options=None):
            asked.append((question, list(options or [])))
            return term2

        app._ask_user_question = fake_ask
        launched = []
        with mock.patch.object(
            editor, "detect_mt5_versions", return_value=[term1, term2]
        ):
            with mock.patch.object(
                editor,
                "_mt5_launch_detached",
                side_effect=lambda argv, cwd=None: launched.append(list(argv)),
            ):
                result = app._handle_tool({"tool": "open_mt5"}, threading.Event())
        self.assertIn("MetaTrader 5 باز شد", result)
        self.assertEqual(len(asked), 1)
        self.assertIn("2 نسخه", asked[0][0])
        self.assertEqual(asked[0][1], [term1, term2])
        self.assertEqual(
            launched[0][0], os.path.join(term2, "terminal64.exe")
        )

    def test_open_mt5_no_version_chosen_does_not_launch(self):
        term1 = self.term
        term2, _, _ = self.make_tree(root=os.path.join(self.tmp, "v2"), name="MT5v2")
        app = self.make_app()
        app._ask_user_question = lambda *a, **k: None
        with mock.patch.object(
            editor, "detect_mt5_versions", return_value=[term1, term2]
        ):
            with mock.patch.object(editor, "_mt5_launch_detached") as launch:
                result = app._handle_tool({"tool": "open_mt5"}, threading.Event())
        self.assertIn("انتخاب نکرد", result)
        launch.assert_not_called()

    def test_open_mt5_single_version_runs_without_question(self):
        app = self.make_app()
        app._ask_user_question = mock.Mock(
            side_effect=AssertionError("must not ask with one version")
        )
        launched = []
        with mock.patch.object(
            editor, "detect_mt5_versions", return_value=[self.term]
        ):
            with mock.patch.object(editor, "detect_mt5", return_value=self.info):
                with mock.patch.object(
                    editor,
                    "_mt5_launch_detached",
                    side_effect=lambda argv, cwd=None: launched.append(list(argv)),
                ):
                    result = app._handle_tool(
                        {"tool": "open_mt5"}, threading.Event()
                    )
        self.assertIn("MetaTrader 5 باز شد", result)
        self.assertEqual(len(launched), 1)
        app._ask_user_question.assert_not_called()

    def test_no_folder_answer_keeps_the_not_found_error(self):
        app = self.make_app()
        app._ask_mt5_folder = lambda cancel: None
        real_detect = editor.detect_mt5

        def detect(config=None):
            return real_detect(
                config=editor.load_mt5_config() if config is None else config,
                env={}, appdata_dir="", origins_dir="", search_dirs=[],
            )

        with mock.patch.object(editor, "detect_mt5_versions", return_value=[]):
            with mock.patch.object(editor, "detect_mt5", side_effect=detect):
                result = app._handle_tool(
                    {"tool": "open_mt5"}, threading.Event()
                )
        self.assertIn("پیدا نشد", result)
        self.assertEqual(editor.load_mt5_config()["terminal_dir"], "")


if __name__ == "__main__":
    unittest.main()
