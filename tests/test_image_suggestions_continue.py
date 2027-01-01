# -*- coding: utf-8 -*-
"""Tests for image attachments, clickable suggestion buttons, and stopping
then continuing with «ادامه بده».

Run from the project root:
    python -m unittest discover -s tests -v
"""

import base64
import importlib.util
import json
import os
import struct
import tempfile
import threading
import unittest
import zlib
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_images", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


def sample_png(width=1, height=1, rgb=(255, 0, 0)):
    row = bytearray()
    for _ in range(width):
        row.extend(rgb)
    return editor._encode_png(width, height, [row for _ in range(height)], 2)


def make_dib(width, height, rows, bpp=24, top_down=False, alpha=None):
    """Build an uncompressed CF_DIB image. rows are top-to-bottom pixels."""
    stride = ((width * bpp + 31) // 32) * 4
    order = list(range(height)) if top_down else list(range(height - 1, -1, -1))
    body = bytearray()
    for y in order:
        row = bytearray(stride)
        for x, (r, g, b) in enumerate(rows[y]):
            a = 255 if alpha is None else alpha
            if bpp == 24:
                row[x * 3:x * 3 + 3] = bytes((b, g, r))
            else:
                row[x * 4:x * 4 + 4] = bytes((b, g, r, a))
        body.extend(row)
    header = struct.pack(
        "<IiiHHIIiiII",
        40, width, -height if top_down else height, 1, bpp, 0,
        len(body), 0, 0, 0, 0,
    )
    return header + bytes(body)


def parse_png(png):
    assert png.startswith(editor._PNG_SIGNATURE)
    pos = 8
    chunks = {}
    while pos < len(png):
        length = struct.unpack(">I", png[pos:pos + 4])[0]
        tag = png[pos + 4:pos + 8]
        payload = png[pos + 8:pos + 8 + length]
        pos += 12 + length
        if tag in (b"IHDR", b"IDAT"):
            chunks[tag] = chunks.get(tag, b"") + payload
    width, height, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    raw = zlib.decompress(chunks[b"IDAT"])
    return width, height, depth, color, raw


class ImageHelperTests(unittest.TestCase):
    def test_image_file_to_data_url_valid_and_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "photo.png")
            data = sample_png(2, 2, (10, 20, 30))
            with open(path, "wb") as f:
                f.write(data)
            url, name = editor.image_file_to_data_url(path)
            self.assertEqual(name, "photo.png")
            self.assertTrue(url.startswith("data:image/png;base64,"))
            self.assertEqual(
                base64.b64decode(editor.image_data_url_to_base64(url)), data
            )
            self.assertEqual(editor.image_data_url_mime(url), "image/png")

            bad_ext = os.path.join(tmp, "note.txt")
            with open(bad_ext, "w", encoding="utf-8") as f:
                f.write("hello")
            with self.assertRaises(ValueError):
                editor.image_file_to_data_url(bad_ext)

            bad_content = os.path.join(tmp, "fake.png")
            with open(bad_content, "wb") as f:
                f.write(b"not a png")
            with self.assertRaises(ValueError):
                editor.image_file_to_data_url(bad_content)

            with self.assertRaises(ValueError):
                editor.image_file_to_data_url(os.path.join(tmp, "missing.png"))

    def test_image_file_too_large_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "big.png")
            with open(path, "wb") as f:
                f.write(sample_png() + b"\x00" * 100)
            with mock.patch.object(editor, "MAX_IMAGE_BYTES", 50):
                with self.assertRaises(ValueError):
                    editor.image_file_to_data_url(path)

    def test_dib_24bit_bottom_up_converts_to_png(self):
        dib = make_dib(
            2, 2,
            [[(255, 0, 0), (0, 255, 0)], [(0, 0, 255), (255, 255, 0)]],
            bpp=24,
        )
        width, height, depth, color, raw = parse_png(editor.dib_to_png_bytes(dib))
        self.assertEqual((width, height, depth, color), (2, 2, 8, 2))
        # PNG rows have a leading filter byte (0) and RGB pixels in top-down order.
        self.assertEqual(raw[0], 0)
        self.assertEqual(raw[1:7], bytes([255, 0, 0, 0, 255, 0]))
        self.assertEqual(raw[7], 0)
        self.assertEqual(raw[8:14], bytes([0, 0, 255, 255, 255, 0]))

    def test_dib_32bit_alpha_and_top_down(self):
        opaque_dib = make_dib(1, 2, [[(1, 2, 3)], [(4, 5, 6)]], bpp=32, alpha=0)
        width, height, depth, color, raw = parse_png(editor.dib_to_png_bytes(opaque_dib))
        self.assertEqual((width, height, color), (1, 2, 2))
        self.assertEqual(raw[1:4], bytes((1, 2, 3)))
        self.assertEqual(raw[5:8], bytes((4, 5, 6)))

        alpha_dib = make_dib(
            1, 1, [[(10, 20, 30)]], bpp=32, top_down=True, alpha=128
        )
        width, height, depth, color, raw = parse_png(editor.dib_to_png_bytes(alpha_dib))
        self.assertEqual((width, height, color), (1, 1, 6))
        self.assertEqual(raw[1:5], bytes((10, 20, 30, 128)))

    def test_clipboard_image_data_url_wraps_windows_reader(self):
        png = sample_png()
        with mock.patch.object(
            editor, "_read_windows_clipboard_image",
            return_value=(png, "image/png", "clip.png"),
        ):
            info = editor.clipboard_image_data_url()
        self.assertEqual(info["name"], "clip.png")
        self.assertTrue(info["data_url"].startswith("data:image/png;base64,"))
        with mock.patch.object(editor, "_read_windows_clipboard_image", return_value=None):
            self.assertIsNone(editor.clipboard_image_data_url())


class ImagePayloadTests(unittest.TestCase):
    DATA_URL = "data:image/png;base64,QUJD"

    def test_messages_for_provider_online_parts_and_local_images(self):
        messages = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "قدیمی"},
            {"role": "user", "content": "این عکس را ببین", "_image": self.DATA_URL},
        ]
        online = editor.messages_for_provider(messages, True)
        self.assertEqual(online[0], {"role": "system", "content": "sys"})
        self.assertEqual(online[1], {"role": "user", "content": "قدیمی"})
        self.assertEqual(
            online[2]["content"],
            [
                {"type": "text", "text": "این عکس را ببین"},
                {"type": "image_url", "image_url": {"url": self.DATA_URL}},
            ],
        )
        self.assertNotIn("_image", online[2])
        # Original messages are not mutated.
        self.assertEqual(messages[2]["content"], "این عکس را ببین")
        self.assertIn("_image", messages[2])

        local = editor.messages_for_provider(messages, False)
        self.assertEqual(local[2]["content"], "این عکس را ببین")
        self.assertEqual(local[2]["images"], ["QUJD"])
        self.assertNotIn("_image", local[2])

    def test_messages_without_image_are_unchanged(self):
        messages = [{"role": "user", "content": "سلام"}]
        self.assertIs(editor.messages_for_provider(messages, True), messages)
        self.assertIs(editor.messages_for_provider(messages, False), messages)

    def test_build_messages_attaches_image_only_to_new_user_message(self):
        plain = editor.build_messages("sys", "سلام", [{"role": "user", "content": "قبلی"}])
        self.assertNotIn("_image", plain[-1])
        with_image = editor.build_messages(
            "sys", "عکس", [{"role": "user", "content": "قبلی"}],
            image={"data_url": self.DATA_URL, "name": "a.png"},
        )
        self.assertEqual(with_image[-1]["_image"], self.DATA_URL)
        self.assertNotIn("_image", with_image[1])

    def test_local_chat_messages_sends_images_array(self):
        captured = {}

        class FakeResp:
            headers = {"Content-Type": "application/x-ndjson"}

            def __iter__(self):
                yield (
                    json.dumps(
                        {"message": {"content": "عکس را دیدم"}, "done": True}
                    ).encode("utf-8") + b"\n"
                )

            def close(self):
                pass

            def read(self):
                return b""

        def fake_open(req, timeout, cancel_event, context=None):
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return FakeResp()

        messages = [{"role": "user", "content": "تحلیل کن", "_image": self.DATA_URL}]
        with mock.patch.object(editor, "_cancellable_urlopen", fake_open):
            answer = editor.chat_messages(
                "llava", messages, threading.Event(), online=None
            )
        self.assertEqual(answer, "عکس را دیدم")
        sent = captured["body"]["messages"][-1]
        self.assertEqual(sent["content"], "تحلیل کن")
        self.assertEqual(sent["images"], ["QUJD"])
        self.assertNotIn("_image", sent)


class SuggestionParsingTests(unittest.TestCase):
    def test_suggestions_become_clickable_items(self):
        answer = (
            "این پاسخ کامل است.\n\n"
            "پیشنهادهای بعدی:\n"
            "- توضیح بیشتر بده\n"
            "- یک مثال بزن\n"
            "- گام بعدی را ادامه بده"
        )
        body, suggestions = editor.split_suggestions(answer)
        self.assertEqual(body, "این پاسخ کامل است.")
        self.assertEqual(
            suggestions,
            ["توضیح بیشتر بده", "یک مثال بزن", "گام بعدی را ادامه بده"],
        )

    def test_numbered_and_inline_suggestions(self):
        body, suggestions = editor.split_suggestions(
            "متن پاسخ\nپیشنهادهای بعدی:\n۱. اول\n۲) دوم\n* سوم"
        )
        self.assertEqual(body, "متن پاسخ")
        self.assertEqual(suggestions, ["اول", "دوم", "سوم"])

        body, suggestions = editor.split_suggestions(
            "جواب\nپیشنهادهای بعدی: - یک - دو"
        )
        self.assertEqual(body, "جواب")
        self.assertEqual(suggestions, ["یک", "دو"])

    def test_answer_without_suggestions_is_unchanged(self):
        self.assertEqual(editor.split_suggestions("فقط متن"), ("فقط متن", []))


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

    def insert(self, index, text):
        self.text += text

    def cget(self, key):
        return "normal"

    def tag_ranges(self, tag):
        return ()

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


class AppHarness(unittest.TestCase):
    def setUp(self):
        FakeThread.started = []
        self.chats = []
        self.notes = []
        self.history_added = []

        class FakeRoot:
            def after(self, delay, fn):
                fn()

            def clipboard_get(self):
                raise editor.tk.TclError("no text")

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
        app._queue_continue_next = False
        app._resume_after_stop = False
        app._pending_image = None
        app._resolve_task_backend = lambda: ("model", None)
        app._add_history = lambda role, content: self.history_added.append((role, content))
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

    def submit(self, text=""):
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

    def launched_messages(self):
        return [t.args[0] for t in FakeThread.started]

    def launched_images(self):
        return [t.args[7] if len(t.args) > 7 else None for t in FakeThread.started]


class ImageAppTests(AppHarness):
    def test_send_image_without_text_uses_default_prompt(self):
        image = {"data_url": "data:image/png;base64,QUJD", "name": "photo.png"}
        self.app._pending_image = image
        self.submit("")
        self.assertTrue(self.app.busy)
        item = self.app._queue_items[0]
        self.assertEqual(item["text"], editor.DEFAULT_IMAGE_PROMPT)
        self.assertEqual(item["image"], image)
        self.assertIsNone(self.app._pending_image)
        self.assertEqual(self.launched_images(), [image])
        self.assertEqual(self.launched_messages(), [editor.DEFAULT_IMAGE_PROMPT])
        # The user bubble and saved history mention the attached image.
        user_text = [t for r, t in self.chats if r == "شما"][-1]
        self.assertIn("photo.png", user_text)
        self.assertIn("photo.png", self.history_added[-1][1])
        self.drain()

    def test_image_queued_while_busy_is_sent_with_its_item(self):
        self.submit("A")
        image = {"data_url": "data:image/jpeg;base64,QUJD", "name": "queued.jpg"}
        self.app._pending_image = image
        self.submit("این عکس را ببین")
        self.assertEqual(len(FakeThread.started), 1)
        self.assertEqual(self.app._queue_items[1]["image"], image)
        self.assertIsNone(self.app._pending_image)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "این عکس را ببین"])
        self.assertEqual(self.launched_images(), [None, image])
        self.assertEqual(self.statuses(), ["done", "done"])

    def test_attach_image_file_sets_pending_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pic.png")
            with open(path, "wb") as f:
                f.write(sample_png())
            self.assertTrue(self.app.attach_image_file(path))
        self.assertEqual(self.app._pending_image["name"], "pic.png")
        self.assertTrue(
            self.app._pending_image["data_url"].startswith("data:image/png;base64,")
        )

    def test_attach_bad_image_file_notifies_without_tk_dialog(self):
        self.app.attach_image_file = self.app.attach_image_file
        with mock.patch.object(editor.messagebox, "showwarning") as warn:
            ok = self.app.attach_image_file("Z:\\definitely_missing\\nope.png")
        self.assertFalse(ok)
        self.assertIsNone(self.app._pending_image)
        self.assertTrue(any("پیدا نشد" in text for r, text in self.chats))
        warn.assert_called_once()

    def test_ctrl_v_without_text_pastes_clipboard_image(self):
        image = {"data_url": "data:image/png;base64,QUJD", "name": "clipboard.png"}
        self.app._set_pending_image = mock.Mock()
        with mock.patch.object(
            editor, "clipboard_image_data_url", return_value=image
        ):
            result = self.app._on_paste()
        self.assertEqual(result, "break")
        self.app._set_pending_image.assert_called_once_with(
            image["data_url"], image["name"]
        )

    def test_explicit_paste_image_reports_missing_image(self):
        self.app._set_pending_image = mock.Mock()
        with mock.patch.object(editor, "clipboard_image_data_url", return_value=None):
            result = self.app._paste_image_from_clipboard()
        self.assertEqual(result, "break")
        self.app._set_pending_image.assert_not_called()
        self.assertTrue(any("عکسی پیدا نشد" in text for r, text in self.chats))


class SuggestionAppTests(AppHarness):
    def test_clicked_suggestion_starts_a_task(self):
        self.assertTrue(self.app.submit_suggestion("یک مثال بزن"))
        self.assertTrue(self.app.busy)
        self.assertEqual(self.launched_messages(), ["یک مثال بزن"])
        self.drain()
        self.assertEqual(self.statuses(), ["done"])

    def test_clicked_suggestion_while_busy_is_queued(self):
        self.submit("A")
        self.assertTrue(self.app.submit_suggestion("یک مثال بزن"))
        self.assertEqual(len(FakeThread.started), 1)
        self.assertEqual([it["text"] for it in self.app._queue_items], ["A", "یک مثال بزن"])
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "یک مثال بزن"])

    def test_suggestion_buttons_have_click_handlers(self):
        class FakeFrame:
            def __init__(self, *args, **kwargs):
                self.kw = kwargs
                self.children = []
                self.destroyed = False
                if args:
                    master = args[0]
                    if hasattr(master, "children"):
                        master.children.append(self)

            def pack(self, *args, **kwargs):
                pass

            def destroy(self):
                self.destroyed = True

        class FakeButton(FakeFrame):
            pass

        self.app._bind_chat_wheel = lambda widget: None
        self.app.submit_suggestion = mock.Mock(return_value=True)
        self.app._chat_width = 700
        card = FakeFrame(bg="#fff")
        handle = {
            "card": card,
            "bg": "#fff",
            "suggestions": [],
            "suggestions_frame": None,
        }
        with mock.patch.object(editor.tk, "Frame", FakeFrame), mock.patch.object(
            editor.tk, "Button", FakeButton
        ):
            self.app._set_chat_suggestions(handle, ["گزینه یک", "گزینه دو"])
            frame = handle["suggestions_frame"]
            self.assertIsNotNone(frame)
            buttons = [w for w in frame.children if isinstance(w, FakeButton)]
            self.assertEqual(len(buttons), 2)
            self.assertEqual(
                [b.kw["text"] for b in buttons],
                [editor.bidi_label("گزینه یک"), editor.bidi_label("گزینه دو")],
            )
            buttons[1].kw["command"]()
            self.app.submit_suggestion.assert_called_once_with("گزینه دو")
            # Replacing suggestions destroys the old button frame first.
            old = frame
            self.app._set_chat_suggestions(handle, ["سه"])
            self.assertTrue(old.destroyed)
            self.assertEqual(len(handle["suggestions_frame"].children), 1)


class StopThenContinueTests(AppHarness):
    def test_continue_sent_while_stopping_resumes_pending_queue(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.app.stop()
        self.assertTrue(self.app.busy)
        self.submit("ادامه بده")
        self.assertEqual(self.app.input_text.text, "")
        self.assertTrue(self.app._resume_after_stop)
        # It must not be queued as a fourth command.
        self.assertEqual([it["text"] for it in self.app._queue_items], ["A", "B", "C"])
        self.assertEqual(len(FakeThread.started), 1)
        self.app._finish_task()
        self.assertTrue(self.app.busy)
        self.assertEqual(self.statuses(), ["stopped", "running", "pending"])
        self.assertEqual(self.launched_messages(), ["A", "B"])
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["stopped", "done", "done"])

    def test_continue_sent_while_stopping_reruns_stopped_item_with_hint(self):
        self.submit("A")
        self.app.stop()
        self.submit("ادامه بده")
        self.assertTrue(self.app._resume_after_stop)
        self.assertEqual(len(FakeThread.started), 1)
        self.app._finish_task()
        self.assertTrue(self.app.busy)
        msgs = self.launched_messages()
        self.assertEqual(len(msgs), 2)
        self.assertTrue(msgs[1].startswith("A\n\n"))
        self.assertIn(editor.CONTINUE_HINT, msgs[1])
        self.drain()
        self.assertEqual(self.statuses(), ["done"])

    def test_stop_pauses_and_same_button_continues_pending_items(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.app.stop()
        self.app._finish_task()
        self.assertFalse(self.app.busy)
        self.assertTrue(self.app._paused)
        self.assertTrue(self.app._has_paused_work())
        self.assertEqual(self.statuses(), ["stopped", "pending", "pending"])
        # The stop button now acts as «ادامه».
        self.app._on_stop_or_resume()
        self.assertTrue(self.app.busy)
        self.assertFalse(self.app._paused)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "B", "C"])
        self.assertEqual(self.statuses(), ["stopped", "done", "done"])
        self.assertFalse(self.app._has_paused_work())

    def test_resume_button_reruns_stopped_single_task_with_hint(self):
        self.submit("A")
        self.app.stop()
        self.app._finish_task()
        self.assertTrue(self.app._paused)
        self.assertEqual(self.statuses(), ["stopped"])
        self.app._on_stop_or_resume()
        self.assertTrue(self.app.busy)
        msgs = self.launched_messages()
        self.assertEqual(len(msgs), 2)
        self.assertTrue(msgs[1].startswith("A\n\n"))
        self.assertIn(editor.CONTINUE_HINT, msgs[1])
        self.drain()
        self.assertEqual(self.statuses(), ["done"])
        self.assertFalse(self.app._has_paused_work())

    def test_new_task_after_pause_starts_a_fresh_run(self):
        self.submit("A")
        self.submit("B")
        self.app.stop()
        self.app._finish_task()
        self.assertTrue(self.app._paused)
        self.submit("X")
        self.assertTrue(self.app.busy)
        self.assertEqual([it["text"] for it in self.app._queue_items], ["X"])
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "X"])
        self.assertEqual(self.statuses(), ["done"])

    def test_jump_to_specific_task_continues_it_after_pause(self):
        self.submit("A")
        self.submit("B")
        self.submit("C")
        self.app.stop()
        self.app._finish_task()
        self.assertTrue(self.app._paused)
        self.submit("برو به فرمان ۳")
        self.assertTrue(self.app.busy)
        self.drain()
        self.assertEqual(self.launched_messages(), ["A", "C"])
        self.assertFalse(self.app._paused)


if __name__ == "__main__":
    unittest.main()
