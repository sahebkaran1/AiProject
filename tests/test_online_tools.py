# -*- coding: utf-8 -*-
"""Tests for online streaming and native tool calls in tools/editor.py.

A small local HTTP server acts as an OpenAI-compatible API, so the real
HTTP, SSE parsing, failover, and tool loop code runs without a real key.

Run from the project root:
    python -m unittest discover -s tests -v
"""

import importlib.util
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_PATH = os.path.join(ROOT, "tools", "editor.py")


def load_editor():
    spec = importlib.util.spec_from_file_location("editor_under_test_online", EDITOR_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


editor = load_editor()


def sse(obj):
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")


def text_sse(pieces, done=True):
    events = [
        sse({"choices": [{"delta": {"content": p}}]}) for p in pieces
    ]
    if done:
        events.append(b"data: [DONE]\n\n")
    return b"".join(events)


def tool_sse(chunks, text_before=None, done=True):
    """chunks: list of tool_calls deltas for a single choice."""
    events = []
    if text_before:
        events.append(sse({"choices": [{"delta": {"content": text_before}}]}))
    for chunk in chunks:
        events.append(sse({"choices": [{"delta": {"tool_calls": [chunk]}}]}))
    if done:
        events.append(b"data: [DONE]\n\n")
    return b"".join(events)


class FakeServer:
    """One-shot OpenAI-compatible server with a queue of responders."""

    def __init__(self):
        self.requests = []
        self.responses = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length).decode("utf-8", errors="replace")
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                outer.requests.append(
                    {
                        "path": self.path,
                        "headers": dict(self.headers),
                        "body": body,
                    }
                )
                if outer.responses:
                    responder = outer.responses.pop(0)
                else:
                    responder = lambda h, b: (500, "application/json", {"error": {"message": "no responder"}})
                result = responder(self, body)
                if result is None:
                    return
                status, ctype, payload = result
                if isinstance(payload, (dict, list)):
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                elif isinstance(payload, str):
                    data = payload.encode("utf-8")
                else:
                    data = payload
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.base_url = "http://127.0.0.1:%d/v1" % self.port
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)

    def provider(self, name="mock"):
        return {
            "name": name,
            "base_url": self.base_url,
            "model": "mock-model",
            "api_key": "test-key",
            "enabled": True,
        }

    def reply_sse(self, payload):
        self.responses.append(lambda h, b: (200, "text/event-stream; charset=utf-8", payload))

    def reply_json(self, payload, status=200):
        self.responses.append(lambda h, b: (status, "application/json; charset=utf-8", payload))


class OnlineTestCase(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        self.addCleanup(self.server.close)
        self.cancel = threading.Event()

    def chat(self, **kwargs):
        online = kwargs.pop("online", None) or self.server.provider()
        return editor.chat_online_messages(
            online, "mock-model", [{"role": "user", "content": "سلام"}],
            self.cancel, **kwargs
        )


class ToolSpecTests(unittest.TestCase):
    def names(self, specs):
        return [s["function"]["name"] for s in specs]

    def test_file_specs_only(self):
        specs = editor.build_online_tool_specs(use_file=True, use_web=False)
        self.assertEqual(
            self.names(specs),
            ["read_file", "write_file", "edit_file", "list_dir", "make_dir"],
        )

    def test_web_specs_only(self):
        specs = editor.build_online_tool_specs(use_file=False, use_web=True)
        self.assertEqual(self.names(specs), ["search_web", "fetch_url"])

    def test_all_specs(self):
        specs = editor.build_online_tool_specs(True, True)
        self.assertEqual(len(specs), 7)
        for spec in specs:
            self.assertEqual(spec["type"], "function")
            fn = spec["function"]
            params = fn["parameters"]
            self.assertEqual(params["type"], "object")
            for req in params["required"]:
                self.assertIn(req, params["properties"])
            self.assertIn("description", fn)

    def test_no_specs_when_nothing_enabled(self):
        self.assertEqual(editor.build_online_tool_specs(False, False), [])

    def test_parse_tool_arguments(self):
        self.assertEqual(editor._parse_tool_arguments({"path": "a"}), {"path": "a"})
        self.assertEqual(editor._parse_tool_arguments('{"path": "a"}'), {"path": "a"})
        self.assertEqual(editor._parse_tool_arguments(""), {})
        self.assertEqual(editor._parse_tool_arguments("  "), {})
        self.assertIsNone(editor._parse_tool_arguments("{bad json"))
        self.assertIsNone(editor._parse_tool_arguments("[1, 2]"))
        self.assertIsNone(editor._parse_tool_arguments('"text"'))

    def test_normalize_tool_call(self):
        call = editor._normalize_online_tool_call(
            {"id": "x1", "function": {"name": "read_file", "arguments": '{"path": "a.txt"}'}}
        )
        self.assertEqual(call["id"], "x1")
        self.assertEqual(call["name"], "read_file")
        self.assertEqual(call["arguments"], {"path": "a.txt"})
        self.assertEqual(call["raw"], '{"path": "a.txt"}')

    def test_normalize_defaults_and_bad_input(self):
        call = editor._normalize_online_tool_call(
            {"function": {"name": "read_file", "arguments": "{bad"}}, 3
        )
        self.assertEqual(call["id"], "call_3")
        self.assertIsNone(call["arguments"])
        self.assertIsNone(editor._normalize_online_tool_call({"function": {}}))
        self.assertIsNone(editor._normalize_online_tool_call("not a dict"))

    def test_normalize_dict_arguments(self):
        call = editor._normalize_online_tool_call(
            {"id": "a", "function": {"name": "edit_file", "arguments": {"path": "a", "old": "x", "new": "y"}}}
        )
        self.assertEqual(call["arguments"], {"path": "a", "old": "x", "new": "y"})
        self.assertEqual(json.loads(call["raw"]), call["arguments"])

    def test_stream_visible_text(self):
        self.assertEqual(editor.stream_visible_text("سلام دنیا"), "سلام دنیا")
        self.assertEqual(
            editor.stream_visible_text('جواب [[FILE_TOOL]]{"tool":"read_file"}[[/FILE_TOOL]] تمام'),
            "جواب  تمام",
        )
        self.assertEqual(editor.stream_visible_text("در حال خواندن [[FILE_TOOL]]{\"tool\""), "در حال خواندن")
        self.assertEqual(editor.stream_visible_text("متن [["), "متن")
        self.assertEqual(editor.stream_visible_text(""), "")


class StreamingTests(OnlineTestCase):
    def test_streaming_text_pieces(self):
        self.server.reply_sse(text_sse(["سلام", " ", "دنیا"]))
        pieces = []
        answer = self.chat(on_piece=pieces.append)
        self.assertEqual(answer, "سلام دنیا")
        self.assertEqual(pieces, ["سلام", " ", "دنیا"])
        body = self.server.requests[0]["body"]
        self.assertTrue(body["stream"])
        self.assertNotIn("tools", body)
        self.assertEqual(
            self.server.requests[0]["headers"].get("Authorization"), "Bearer test-key"
        )
        self.assertEqual(self.server.requests[0]["path"], "/v1/chat/completions")

    def test_non_streaming_json_text(self):
        self.server.reply_json(
            {"choices": [{"message": {"role": "assistant", "content": "پاسخ کامل"}}]}
        )
        pieces = []
        answer = self.chat(on_piece=pieces.append)
        self.assertEqual(answer, "پاسخ کامل")
        self.assertEqual(pieces, [])

    def test_streaming_content_as_list(self):
        self.server.reply_sse(
            sse({"choices": [{"delta": {"content": [{"type": "text", "text": "ab"}]}}]})
            + sse({"choices": [{"delta": {"content": [{"type": "text", "text": "cd"}]}}]})
            + b"data: [DONE]\n\n"
        )
        pieces = []
        self.assertEqual(self.chat(on_piece=pieces.append), "abcd")
        self.assertEqual(pieces, ["ab", "cd"])

    def test_streaming_error_event(self):
        self.server.reply_sse(
            sse({"error": {"message": "rate limit"}}) + b"data: [DONE]\n\n"
        )
        answer = self.chat()
        self.assertTrue(answer.startswith("[خطا"))
        self.assertIn("rate limit", answer)

    def test_json_error_object(self):
        self.server.reply_json({"error": {"message": "bad key"}})
        answer = self.chat()
        self.assertTrue(answer.startswith("[خطا"))
        self.assertIn("bad key", answer)

    def test_http_error_message(self):
        self.server.reply_json({"error": {"message": "model not found"}}, status=404)
        answer = self.chat()
        self.assertIn("404", answer)
        self.assertIn("model not found", answer)

    def test_cancelled_before_request(self):
        self.cancel.set()
        self.assertEqual(self.chat(), "")
        self.assertEqual(self.server.requests, [])

    def test_missing_endpoint_or_model(self):
        online = {"base_url": "", "model": "", "api_key": ""}
        answer = editor.chat_online_messages(
            online, "", [{"role": "user", "content": "x"}], self.cancel
        )
        self.assertTrue(answer.startswith("[خطا"))

    def test_garbage_sse_lines_are_skipped(self):
        payload = (
            b": keep-alive\n\n"
            b"data: not-json\n\n"
            + sse({"choices": [{"delta": {"content": "ok"}}]})
            + b"data: [DONE]\n\n"
        )
        self.server.reply_sse(payload)
        self.assertEqual(self.chat(), "ok")


class NativeToolStreamTests(OnlineTestCase):
    def test_indexed_tool_call_split_chunks(self):
        self.server.reply_sse(
            tool_sse(
                [
                    {"index": 0, "id": "call_a", "function": {"name": "read_file", "arguments": ""}},
                    {"index": 0, "function": {"arguments": '{"pa'}},
                    {"index": 0, "function": {"arguments": 'th": "a.txt"}'}},
                ]
            )
        )
        calls = []
        answer = self.chat(tools=editor.build_online_tool_specs(True, False), tool_calls_out=calls)
        self.assertEqual(answer, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["id"], "call_a")
        self.assertEqual(calls[0]["name"], "read_file")
        self.assertEqual(calls[0]["arguments"], {"path": "a.txt"})
        self.assertIn("tools", self.server.requests[0]["body"])

    def test_two_indexed_tool_calls(self):
        self.server.reply_sse(
            tool_sse(
                [
                    {"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": '{"path":"a"}'}},
                    {"index": 1, "id": "c2", "function": {"name": "list_dir", "arguments": '{"path":"."}'}},
                ]
            )
        )
        calls = []
        self.chat(tool_calls_out=calls)
        self.assertEqual([c["id"] for c in calls], ["c1", "c2"])
        self.assertEqual([c["name"] for c in calls], ["read_file", "list_dir"])
        self.assertEqual(calls[1]["arguments"], {"path": "."})

    def test_unindexed_two_tool_calls(self):
        self.server.reply_sse(
            tool_sse(
                [
                    {"id": "c1", "function": {"name": "read_file", "arguments": '{"path":"a"}'}},
                    {"id": "c2", "function": {"name": "read_file", "arguments": '{"path":"b"}'}},
                ]
            )
        )
        calls = []
        self.chat(tool_calls_out=calls)
        self.assertEqual(len(calls), 2)
        self.assertEqual([c["arguments"]["path"] for c in calls], ["a", "b"])

    def test_unindexed_split_arguments_stay_one_call(self):
        self.server.reply_sse(
            tool_sse(
                [
                    {"function": {"name": "read_file", "arguments": '{"pa'}},
                    {"function": {"arguments": 'th":"a"}'}},
                ]
            )
        )
        calls = []
        self.chat(tool_calls_out=calls)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "read_file")
        self.assertEqual(calls[0]["arguments"], {"path": "a"})

    def test_repeated_name_not_duplicated(self):
        self.server.reply_sse(
            tool_sse(
                [
                    {"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": ""}},
                    {"index": 0, "function": {"name": "read_file", "arguments": '{"path":"a"}'}},
                ]
            )
        )
        calls = []
        self.chat(tool_calls_out=calls)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "read_file")

    def test_text_before_tool_call(self):
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c1", "function": {"name": "list_dir", "arguments": '{"path":"."}'}}],
                text_before="بررسی می‌کنم.",
            )
        )
        pieces = []
        calls = []
        answer = self.chat(on_piece=pieces.append, tool_calls_out=calls)
        self.assertEqual(answer, "بررسی می‌کنم.")
        self.assertEqual(pieces, ["بررسی می‌کنم."])
        self.assertEqual(len(calls), 1)

    def test_non_streaming_json_tool_calls(self):
        self.server.reply_json(
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "read_file", "arguments": '{"path":"x.py"}'},
                                }
                            ],
                        }
                    }
                ]
            }
        )
        calls = []
        answer = self.chat(tool_calls_out=calls)
        self.assertEqual(answer, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["arguments"], {"path": "x.py"})

    def test_fallback_to_second_provider_with_tools(self):
        first = self.server.provider("bad")
        second = self.server.provider("good")
        online = {"providers": [first, second]}
        self.server.reply_json({"error": {"message": "boom"}}, status=500)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c9", "function": {"name": "read_file", "arguments": '{"path":"ok"}'}}]
            )
        )
        calls = []
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel,
            tools=editor.build_online_tool_specs(True, False), tool_calls_out=calls,
        )
        self.assertEqual(answer, "")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["id"], "c9")
        self.assertEqual(editor.LAST_ONLINE_USED["name"], "good")
        self.assertEqual(len(self.server.requests), 2)

    def test_retry_once_after_temporary_error(self):
        online = {"providers": [self.server.provider("flaky")]}
        self.server.reply_json({"error": {"message": "upstream timeout"}}, status=503)
        self.server.reply_sse(text_sse(["بازیابی شد"]))
        pieces = []
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel,
            on_piece=pieces.append,
        )
        self.assertEqual(answer, "بازیابی شد")
        self.assertEqual(pieces, ["بازیابی شد"])
        self.assertEqual(len(self.server.requests), 2)

    def test_retry_happens_even_without_on_piece(self):
        online = {"providers": [self.server.provider("flaky")]}
        self.server.reply_json({"error": {"message": "Bad Gateway"}}, status=502)
        self.server.reply_sse(text_sse(["ok"]))
        self.assertEqual(
            editor.chat_online_fallback(
                online, [{"role": "user", "content": "x"}], self.cancel
            ),
            "ok",
        )
        self.assertEqual(len(self.server.requests), 2)

    def test_permanent_error_is_not_retried(self):
        online = {"providers": [self.server.provider("bad")]}
        self.server.reply_json({"error": {"message": "invalid key"}}, status=401)
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel
        )
        self.assertIn("401", answer)
        self.assertEqual(len(self.server.requests), 1)

    def test_no_retry_after_text_already_streamed(self):
        online = {"providers": [self.server.provider("mid")]}
        self.server.reply_sse(
            sse({"choices": [{"delta": {"content": "نیمه"}}]})
            + sse({"error": {"message": "read timed out"}})
        )
        pieces = []
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel,
            on_piece=pieces.append,
        )
        self.assertEqual(pieces, ["نیمه"])
        self.assertTrue(answer.startswith("[خطا"))
        self.assertEqual(len(self.server.requests), 1)

    def test_retry_then_second_failure_moves_to_next_provider(self):
        online = {
            "providers": [self.server.provider("flaky"), self.server.provider("backup")]
        }
        self.server.reply_json({"error": {"message": "timeout"}}, status=504)
        self.server.reply_json({"error": {"message": "timeout"}}, status=504)
        self.server.reply_sse(text_sse(["از سرویس دوم"]))
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel
        )
        self.assertEqual(answer, "از سرویس دوم")
        self.assertEqual(len(self.server.requests), 3)

    def test_transient_error_detection(self):
        self.assertTrue(editor._is_transient_online_error("[خطا: The read operation timed out]"))
        self.assertTrue(editor._is_transient_online_error("[خطا: <urlopen error _ssl.c:993: The handshake operation timed out>]"))
        self.assertTrue(editor._is_transient_online_error("[خطا 503: busy]"))
        self.assertFalse(editor._is_transient_online_error("[خطا 401: invalid key]"))
        self.assertFalse(editor._is_transient_online_error("پاسخ درست"))
        self.assertFalse(editor._is_transient_online_error(""))

    def test_all_providers_fail(self):
        online = {"providers": [self.server.provider("a"), self.server.provider("b")]}
        self.server.reply_json({"error": {"message": "x"}}, status=500)
        self.server.reply_json({"error": {"message": "y"}}, status=500)
        answer = editor.chat_online_fallback(online, [{"role": "user", "content": "x"}], self.cancel)
        self.assertTrue(answer.startswith("[خطا: هیچ‌کدام از سرویس‌های آنلاین"))
        self.assertIn("a:", answer)
        self.assertIn("b:", answer)


class FailoverSpeedTests(OnlineTestCase):
    def test_timeout_by_api_key(self):
        self.assertEqual(editor._online_timeout({"api_key": "k"}), editor.ONLINE_TIMEOUT)
        self.assertEqual(editor._online_timeout({"api_key": ""}), editor.ONLINE_FREE_TIMEOUT)
        self.assertEqual(editor._online_timeout({"api_key": "  "}), editor.ONLINE_FREE_TIMEOUT)
        self.assertEqual(editor._online_timeout({}), editor.ONLINE_FREE_TIMEOUT)
        self.assertLess(editor.ONLINE_FREE_TIMEOUT, editor.ONLINE_TIMEOUT)

    def test_request_uses_provider_timeout(self):
        seen = []
        original = editor._cancellable_urlopen

        def fake_open(req, timeout, cancel_event, context=None):
            seen.append(timeout)
            return None

        editor._cancellable_urlopen = fake_open
        self.addCleanup(lambda: setattr(editor, "_cancellable_urlopen", original))
        messages = [{"role": "user", "content": "x"}]
        free = self.server.provider("free")
        free["api_key"] = ""
        self.assertEqual(editor.chat_online_messages(free, "m", messages, self.cancel), "")
        self.assertEqual(
            editor.chat_online_messages(self.server.provider(), "m", messages, self.cancel),
            "",
        )
        self.assertEqual(seen, [editor.ONLINE_FREE_TIMEOUT, editor.ONLINE_TIMEOUT])

    def test_no_key_provider_does_not_retry_transient_error(self):
        free = self.server.provider("free")
        free["api_key"] = ""
        online = {"providers": [free]}
        self.server.reply_json({"error": {"message": "Bad Gateway"}}, status=502)
        self.server.reply_sse(text_sse(["بازیابی شد"]))
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel
        )
        self.assertTrue(answer.startswith("[خطا"))
        self.assertEqual(len(self.server.requests), 1)

    def test_no_key_provider_fails_over_at_once(self):
        free = self.server.provider("free")
        free["api_key"] = ""
        online = {"providers": [free, self.server.provider("keyed")]}
        self.server.reply_json({"error": {"message": "upstream timeout"}}, status=503)
        self.server.reply_sse(text_sse(["از سرویس دوم"]))
        answer = editor.chat_online_fallback(
            online, [{"role": "user", "content": "x"}], self.cancel
        )
        self.assertEqual(answer, "از سرویس دوم")
        self.assertEqual(len(self.server.requests), 2)


class FakeVar:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class FakeApp:
    """Minimal EditorApp stand-in for testing _answer_with_tools without Tk."""

    def __init__(self, use_file=True, use_web=False):
        self.file_access_var = FakeVar(use_file)
        self.web_access_var = FakeVar(use_web)
        self.tool_calls = []
        self.pieces = []
        self.tool_results = {}

    def _system_with_skills(self, system):
        return system

    def _handle_tool(self, call, cancel):
        self.tool_calls.append(dict(call))
        return self.tool_results.get(call.get("tool"), "نتیجه: " + str(call.get("tool")))


def make_app(use_file=True, use_web=False):
    app = editor.EditorApp.__new__(editor.EditorApp)
    fake = FakeApp(use_file, use_web)
    app.file_access_var = fake.file_access_var
    app.web_access_var = fake.web_access_var
    app._system_with_skills = fake._system_with_skills
    app._handle_tool = fake._handle_tool
    return app, fake


class ToolLoopTests(OnlineTestCase):
    def run_loop(self, app, online=None, **kwargs):
        online = online or self.server.provider()
        return app._answer_with_tools(
            "فایل a.txt را بخوان", "SYS", "mock-model", online, self.cancel,
            history=[], **kwargs
        )

    def test_native_tool_round_trip(self):
        app, fake = make_app(True, False)
        fake.tool_results["read_file"] = "محتوای فایل: سلام"
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "call_1", "function": {"name": "read_file", "arguments": '{"path":"a.txt"}'}}]
            )
        )
        self.server.reply_sse(text_sse(["فایل ", "خوانده شد."]))
        pieces = []
        answer = self.run_loop(app, on_piece=pieces.append)
        self.assertEqual(answer, "فایل خوانده شد.")
        self.assertEqual(len(fake.tool_calls), 1)
        self.assertEqual(fake.tool_calls[0]["tool"], "read_file")
        self.assertEqual(fake.tool_calls[0]["path"], "a.txt")
        self.assertEqual("".join(pieces), "فایل خوانده شد.")

        self.assertEqual(len(self.server.requests), 2)
        first_body = self.server.requests[0]["body"]
        self.assertEqual(
            [t["function"]["name"] for t in first_body["tools"]],
            ["read_file", "write_file", "edit_file", "list_dir", "make_dir"],
        )
        sys_msg = first_body["messages"][0]
        self.assertEqual(sys_msg["role"], "system")
        self.assertIn(editor.NATIVE_TOOL_SYSTEM, sys_msg["content"])
        self.assertNotIn("[[FILE_TOOL]]", sys_msg["content"])

        second_body = self.server.requests[1]["body"]
        msgs = second_body["messages"]
        self.assertEqual(msgs[-2]["role"], "assistant")
        self.assertEqual(msgs[-2]["tool_calls"][0]["id"], "call_1")
        self.assertEqual(msgs[-2]["tool_calls"][0]["function"]["name"], "read_file")
        self.assertEqual(msgs[-2]["tool_calls"][0]["function"]["arguments"], '{"path":"a.txt"}')
        self.assertEqual(msgs[-1], {
            "role": "tool", "tool_call_id": "call_1", "content": "محتوای فایل: سلام"
        })

    def test_interim_note_kept_before_final_answer(self):
        app, fake = make_app(True, False)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c1", "function": {"name": "list_dir", "arguments": '{"path":"."}'}}],
                text_before="اول لیست را می‌بینم.",
            )
        )
        self.server.reply_sse(text_sse(["تمام شد."]))
        pieces = []
        answer = self.run_loop(app, on_piece=pieces.append)
        self.assertEqual(answer, "تمام شد.")
        self.assertEqual("".join(pieces), "اول لیست را می‌بینم.\n\nتمام شد.")

    def test_disallowed_tool_gets_error_result(self):
        app, fake = make_app(True, False)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c1", "function": {"name": "search_web", "arguments": '{"query":"x"}'}}]
            )
        )
        self.server.reply_sse(text_sse(["جواب نهایی"]))
        answer = self.run_loop(app)
        self.assertEqual(answer, "جواب نهایی")
        self.assertEqual(fake.tool_calls, [])
        tool_msg = self.server.requests[1]["body"]["messages"][-1]
        self.assertEqual(tool_msg["role"], "tool")
        self.assertIn("اجازه ندارد", tool_msg["content"])
        self.assertIn("search_web", tool_msg["content"])

    def test_unknown_tool_from_api_rejected(self):
        app, fake = make_app(True, True)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c1", "function": {"name": "delete_all", "arguments": "{}"}}]
            )
        )
        self.server.reply_sse(text_sse(["باشه"]))
        answer = self.run_loop(app)
        self.assertEqual(answer, "باشه")
        self.assertEqual(fake.tool_calls, [])
        tool_msg = self.server.requests[1]["body"]["messages"][-1]
        self.assertIn("اجازه ندارد", tool_msg["content"])

    def test_invalid_arguments_sent_back_as_error(self):
        app, fake = make_app(True, False)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": "{bad json"}}]
            )
        )
        self.server.reply_sse(text_sse(["دوباره تلاش شد"]))
        answer = self.run_loop(app)
        self.assertEqual(answer, "دوباره تلاش شد")
        self.assertEqual(fake.tool_calls, [])
        tool_msg = self.server.requests[1]["body"]["messages"][-1]
        self.assertIn("قابل خواندن نیست", tool_msg["content"])

    def test_max_rounds_without_final_answer(self):
        app, fake = make_app(True, False)
        for i in range(3):
            self.server.reply_sse(
                tool_sse(
                    [{"index": 0, "id": "c%d" % i, "function": {"name": "list_dir", "arguments": '{"path":"."}'}}]
                )
            )
        answer = self.run_loop(app, max_rounds=2)
        self.assertTrue(answer.startswith("[خطا"))
        self.assertIn("2", answer)
        self.assertEqual(len(fake.tool_calls), 2)

    def test_web_tools_only_when_web_enabled(self):
        app, fake = make_app(False, True)
        self.server.reply_sse(
            tool_sse(
                [{"index": 0, "id": "w1", "function": {"name": "fetch_url", "arguments": '{"url":"https://example.com"}'}}]
            )
        )
        self.server.reply_sse(text_sse(["خلاصه صفحه"]))
        answer = self.run_loop(app)
        self.assertEqual(answer, "خلاصه صفحه")
        self.assertEqual(fake.tool_calls[0]["tool"], "fetch_url")
        self.assertEqual(fake.tool_calls[0]["url"], "https://example.com")
        names = [t["function"]["name"] for t in self.server.requests[0]["body"]["tools"]]
        self.assertEqual(names, ["search_web", "fetch_url"])

    def test_local_ollama_mode_can_fall_back_to_block_tools(self):
        # Without online config, the old text block protocol still works.
        app, fake = make_app(True, False)
        # Patch chat_messages used inside the module to avoid a real Ollama call.
        original = editor.chat_messages
        replies = [
            '[[FILE_TOOL]]{"tool": "read_file", "path": "a.txt"}[[/FILE_TOOL]]',
            "نتیجه نهایی",
        ]

        def fake_chat(model, messages, cancel, **kwargs):
            self.assertIsNone(kwargs.get("tools"))
            return replies.pop(0)

        editor.chat_messages = fake_chat
        self.addCleanup(lambda: setattr(editor, "chat_messages", original))
        answer = app._answer_with_tools("بخوان", "SYS", "local-model", None, self.cancel, history=[])
        self.assertEqual(answer, "نتیجه نهایی")
        self.assertEqual(len(fake.tool_calls), 1)
        self.assertEqual(fake.tool_calls[0]["tool"], "read_file")


class ApprovalDetailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = tmp.name

    def path(self, rel):
        return os.path.join(self.ws, rel)

    def test_new_file_shows_content_preview(self):
        detail = editor.approval_detail(
            "write_file", self.path("new.txt"), {"content": "خط اول\nخط دوم"}
        )
        self.assertIn("فایل جدید ساخته می‌شود.", detail)
        self.assertIn("پیش‌نمایش محتوا:", detail)
        self.assertIn("خط اول\nخط دوم", detail)

    def test_overwrite_shows_added_and_removed_lines(self):
        with open(self.path("a.txt"), "w", encoding="utf-8") as f:
            f.write("سلام\nقدیمی")
        detail = editor.approval_detail(
            "write_file", self.path("a.txt"), {"content": "سلام\nجدید"}
        )
        self.assertIn("جایگزین می‌شود", detail)
        self.assertIn("-قدیمی", detail)
        self.assertIn("+جدید", detail)
        self.assertNotIn("تغییری ندارد", detail)

    def test_overwrite_with_same_content_says_no_change(self):
        with open(self.path("a.txt"), "w", encoding="utf-8") as f:
            f.write("یکسان")
        detail = editor.approval_detail(
            "write_file", self.path("a.txt"), {"content": "یکسان"}
        )
        self.assertIn("محتوا تغییری ندارد.", detail)

    def test_long_content_and_diff_are_clipped(self):
        with open(self.path("big.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join("old %d" % i for i in range(10)))
        new = "\n".join("new %d" % i for i in range(10))
        detail = editor.approval_detail("write_file", self.path("big.txt"), {"content": new})
        self.assertIn("خط تغییر دیگر)", detail)
        self.assertLess(detail.count("\n"), 15)
        long_detail = editor.approval_detail(
            "write_file", self.path("fresh.txt"), {"content": "x" * 1000}
        )
        self.assertIn("بقیهٔ متن نمایش داده نشد", long_detail)
        self.assertIn("حجم محتوا: 1000 کاراکتر", long_detail)

    def test_edit_shows_old_and_new_text(self):
        detail = editor.approval_detail(
            "edit_file", self.path("a.txt"), {"old": "متن قدیم", "new": "متن تازه"}
        )
        self.assertIn("تغییر متن: 8 کاراکتر به 8 کاراکتر", detail)
        self.assertIn("متن قدیم (-):\nمتن قدیم", detail)
        self.assertIn("متن جدید (+):\nمتن تازه", detail)

    def test_edit_with_empty_new_text(self):
        detail = editor.approval_detail(
            "edit_file", self.path("a.txt"), {"old": "حذف", "new": ""}
        )
        self.assertIn("متن جدید (+):\n(خالی)", detail)


if __name__ == "__main__":
    unittest.main()
