# -*- coding: utf-8 -*-
"""editor.py - Chat + Task Steps (Tkinter)
Run: python editor.py

Simple questions get a direct answer in one request.
Only questions that need analysis are split into steps and run one by one.
"""

import difflib
import html as html_lib
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, messagebox


BASE = "http://127.0.0.1:11434"
APP_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(APP_DIR)
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "online_config.json")
HISTORY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_history.json")
SKILLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")
SKILLS_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills_config.json")
ONLINE_TIMEOUT = 90
ONLINE_FREE_TIMEOUT = 20
PREFERRED_MODELS = (
    "nanbeige/Nanbeige4.3-3B",
    "qwen2.5:7b",
    "qwen2.5:3b",
    "llama3.2:3b",
)

DIRECT_SYSTEM = "شما یک دستیار فارسی هستید. به پیام کاربر مستقیم و کامل جواب بده."
PLAN_SYSTEM = (
    "شما یک برنامه‌ریز هستید که کارهای پیچیده را به مراحل کوچک تقسیم می‌کند. "
    "فقط مراحل را بنویس، توضیح اضافی نده."
)
STEP_SYSTEM = "شما یک دستیار فارسی هستید که هر مرحله را اجرا می‌کند. فقط نتیجه این مرحله را بنویس."

FILE_TOOL_SYSTEM = (
    "شما به فایل‌های سیستم دسترسی دارید. "
    "برای انجام کار روی فایل، فقط یک بلوک به این شکل بنویس:\n"
    "[[FILE_TOOL]]\n"
    '{"tool": "read_file", "path": "مسیر کامل فایل"}\n'
    "[[/FILE_TOOL]]\n"
    "ابزارها: read_file (path)، write_file (path و content)، edit_file (path و old و new)، "
    "list_dir (path)، make_dir (path). هر بار فقط یک ابزار را صدا بزن. "
    "بعد از دیدن نتیجه ابزار، ادامه کار را انجام بده یا جواب نهایی را بنویس. "
    "مسیرها را نسبت به پوشهٔ کاری پروژه بنویس؛ مسیر بیرون از پوشهٔ کاری مجاز نیست. "
    "فایل‌های تنظیمات و تاریخچه قابل خواندن یا تغییر نیستند. "
    "اگر کاربر کار روی فایل نخواست، فقط جواب بده."
)

NATIVE_TOOL_SYSTEM = (
    "برای کار با فایل یا وب از ابزارهای تعریف‌شده استفاده کن. "
    "هر ابزار را با آرگومان درست صدا بزن و بعد از دیدن نتیجه، ادامه بده یا جواب نهایی را بنویس."
)

TOOL_BLOCK_RE = re.compile(r"\[\[(FILE|WEB)_TOOL\]\](.*?)\[\[/\1_TOOL\]\]", re.S)
TOOL_NAMES = (
    "search_web", "fetch_url", "read_file", "write_file",
    "edit_file", "list_dir", "make_dir",
)
ALT_TOOL_RE = re.compile(
    r"\[\[(%s)\]\](.*?)\[\[/\1\]\]" % "|".join(TOOL_NAMES), re.S | re.I
)
ARG_NAME = {
    "search_web": "query", "fetch_url": "url",
    "read_file": "path", "write_file": "path", "edit_file": "path",
    "list_dir": "path", "make_dir": "path",
}

WEB_TOOL_SYSTEM = (
    "شما به اینترنت دسترسی دارید. "
    "برای کار وب، فقط یک بلوک به این شکل بنویس:\n"
    "[[WEB_TOOL]]\n"
    '{"tool": "search_web", "query": "عبارت جست‌وجو"}\n'
    "[[/WEB_TOOL]]\n"
    "ابزارها: search_web (query) برای جست‌وجوی وب، fetch_url (url) برای خواندن یک صفحه وب. "
    "هر بار فقط یک ابزار را صدا بزن. "
    "بعد از دیدن نتیجه ابزار، ادامه کار را انجام بده یا جواب نهایی را بنویس."
)

WEB_LABELS = {
    "fetch_url": "خواندن صفحه وب",
    "search_web": "جست‌وجوی وب",
}

MAX_WEB_CHARS = 20000

TOOL_LABELS = {
    "read_file": "خواندن فایل",
    "write_file": "نوشتن فایل جدید یا جایگزینی فایل",
    "edit_file": "ویرایش فایل",
    "list_dir": "دیدن لیست پوشه",
    "make_dir": "ساختن پوشه جدید",
}

MAX_READ_BYTES = 200000
MAX_READ_CHARS = 20000
MAX_WRITE_CHARS = 2000000

# Files the model must never read or change (API keys, chat history, settings).
BLOCKED_FILES = tuple(
    os.path.normcase(os.path.realpath(p))
    for p in (CONFIG_PATH, HISTORY_PATH, SKILLS_CONFIG_PATH)
)
WRITE_TOOLS = ("write_file", "edit_file")
BACKUP_DIR_NAME = ".editor_backups"
BACKUP_INDEX_NAME = "index.json"


# ---------- cancellable HTTP registry ----------
_ACTIVE_RESPONSES = set()
_ACTIVE_LOCK = threading.Lock()


def _register_response(resp):
    if resp is None:
        return
    with _ACTIVE_LOCK:
        _ACTIVE_RESPONSES.add(resp)


def _unregister_response(resp):
    if resp is None:
        return
    with _ACTIVE_LOCK:
        _ACTIVE_RESPONSES.discard(resp)


def _close_response(resp):
    """Close an HTTP response and its underlying socket."""
    if resp is None:
        return
    try:
        fp = getattr(resp, "fp", None)
        raw = getattr(fp, "raw", None) if fp is not None else None
        sock = getattr(raw, "_sock", None) if raw is not None else None
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
        if raw is not None:
            try:
                raw.close()
            except Exception:
                pass
    except Exception:
        pass
    try:
        resp.close()
    except Exception:
        pass
    try:
        if hasattr(resp, "_close_conn"):
            resp._close_conn()
    except Exception:
        pass


def _cancellable_urlopen(req, timeout, cancel_event, context=None):
    """Run urlopen in a worker thread so Stop can abandon a connect hang.

    Returns the response, or None if cancelled. Raises on other errors.
    """
    if cancel_event is None:
        return urllib.request.urlopen(req, timeout=timeout, context=context)

    result = {"resp": None, "exc": None}
    done = threading.Event()

    def worker():
        try:
            if cancel_event.is_set():
                return
            resp = urllib.request.urlopen(req, timeout=timeout, context=context)
            if cancel_event.is_set():
                _close_response(resp)
                return
            result["resp"] = resp
            _register_response(resp)
        except Exception as exc:
            result["exc"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    while not done.wait(0.1):
        if cancel_event.is_set():
            return None
    if cancel_event.is_set():
        if result["resp"] is not None:
            _unregister_response(result["resp"])
            _close_response(result["resp"])
        return None
    if result["exc"] is not None:
        raise result["exc"]
    return result["resp"]


def close_active_responses():
    """Close every HTTP response that is currently being read.

    Used by the Stop button so a blocked read returns at once instead of
    waiting for the network timeout. Closing the underlying socket is needed
    because closing the response object alone does not unblock a read on
    Windows.
    """
    with _ACTIVE_LOCK:
        items = list(_ACTIVE_RESPONSES)
        _ACTIVE_RESPONSES.clear()
    for resp in items:
        # Close the underlying socket first so a blocked read unblocks.
        try:
            fp = getattr(resp, "fp", None)
            raw = getattr(fp, "raw", None) if fp is not None else None
            sock = getattr(raw, "_sock", None) if raw is not None else None
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            if raw is not None:
                try:
                    raw.close()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            resp.close()
        except Exception:
            pass
        try:
            if hasattr(resp, "_close_conn"):
                resp._close_conn()
        except Exception:
            pass


# ---------- model helpers ----------
def get_installed_models():
    req = urllib.request.Request(BASE + "/api/tags")
    resp = urllib.request.urlopen(req, timeout=10)
    _register_response(resp)
    try:
        data = json.loads(resp.read().decode("utf-8"))
        return [m["name"] for m in data.get("models", [])]
    finally:
        _unregister_response(resp)
        try:
            resp.close()
        except Exception:
            pass


def resolve_model_name(wanted, installed):
    if not installed:
        return None
    if wanted:
        for name in installed:
            if name == wanted or name.startswith(wanted):
                return name
    for pref in PREFERRED_MODELS:
        for name in installed:
            if name == pref or name.startswith(pref):
                return name
    return installed[0]


def _ssl_context():
    """Use certifi roots when available; Windows store fails on some sites."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def _clean_provider(item, fallback_name=""):
    return {
        "name": str(item.get("name") or fallback_name or "").strip(),
        "base_url": str(item.get("base_url") or "").strip(),
        "api_key": str(item.get("api_key") or "").strip(),
        "model": str(item.get("model") or "").strip(),
        "enabled": bool(item.get("enabled", True)),
    }


def normalize_online_config(data):
    """Accept the new providers list and the old single-provider file."""
    cfg = {"use_online": False, "providers": [], "local_model": ""}
    if not isinstance(data, dict):
        return cfg
    cfg["use_online"] = bool(data.get("use_online"))
    cfg["local_model"] = str(data.get("local_model") or "").strip()
    items = data.get("providers")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            p = _clean_provider(item)
            if not p["name"]:
                p["name"] = p["model"] or "سرویس"
            if p["base_url"] or p["api_key"] or p["model"]:
                cfg["providers"].append(p)
    elif data.get("base_url") and data.get("model"):
        cfg["providers"].append(_clean_provider(data, "سرویس ذخیره‌شده"))
    return cfg


def load_online_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = {}
    return normalize_online_config(data)


def save_online_config(cfg, quiet=False):
    """Save all providers to CONFIG_PATH so the next start reads them."""
    try:
        providers = []
        for item in (cfg or {}).get("providers") or []:
            if not isinstance(item, dict):
                continue
            p = _clean_provider(item)
            if not (p["base_url"] or p["api_key"] or p["model"]):
                continue
            if not p["name"]:
                p["name"] = p["model"] or "سرویس"
            providers.append(p)
        data = {
            "use_online": bool((cfg or {}).get("use_online")),
            "providers": providers,
            "local_model": str((cfg or {}).get("local_model") or "").strip(),
        }
        tmp_path = CONFIG_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, CONFIG_PATH)
        return True
    except Exception as exc:
        if not quiet:
            messagebox.showerror("خطا", "ذخیره تنظیمات ناموفق بود: " + str(exc))
        return False


def online_endpoint(base_url):
    """Turn a site/API address into a chat/completions endpoint."""
    url = (base_url or "").strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    url = url.rstrip("/")
    if url.lower().endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _content_text(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, dict):
                out.append(str(item.get("text") or ""))
            elif isinstance(item, str):
                out.append(item)
        return "".join(out)
    return ""


def enabled_online_providers(online):
    """Return the providers that are enabled and complete, in file order."""
    if not isinstance(online, dict):
        return []
    items = online.get("providers")
    if isinstance(items, list):
        out = []
        for p in items:
            if not isinstance(p, dict) or not p.get("enabled", True):
                continue
            if online_endpoint(p.get("base_url", "")) and (p.get("model") or "").strip():
                out.append(p)
        return out
    if online.get("base_url") and (online.get("model") or "").strip():
        return [online]
    return []


def _is_online_error(text):
    value = (text or "").strip()
    return not value or value.startswith("[خطا")


_TRANSIENT_ERROR_MARKERS = (
    "timed out", "timeout", "handshake", "urlopen error", "connection",
    "remote end closed", "reset by peer", "incomplete read", "temporarily",
    "bad gateway", "service unavailable", "[خطا 502", "[خطا 503", "[خطا 504",
)


def _is_transient_online_error(text):
    """True for network or temporary server errors worth one more try."""
    low = (text or "").lower()
    if not low.startswith("[خطا"):
        return False
    return any(marker in low for marker in _TRANSIENT_ERROR_MARKERS)


def _online_timeout(provider):
    """Short timeout for providers without a key so failover stays fast."""
    key = str((provider or {}).get("api_key") or "").strip()
    return ONLINE_TIMEOUT if key else ONLINE_FREE_TIMEOUT


_ONLINE_TOOL_DEFS = {
    "read_file": (
        "Read a text file inside the project folder.",
        {"path": "File path relative to the project folder."},
        ["path"],
    ),
    "write_file": (
        "Create a file or replace all of its content inside the project folder.",
        {"path": "File path relative to the project folder.", "content": "Full new file content."},
        ["path", "content"],
    ),
    "edit_file": (
        "Replace the first match of old text with new text in a file inside the project folder.",
        {
            "path": "File path relative to the project folder.",
            "old": "Exact old text to find.",
            "new": "Replacement text.",
        },
        ["path", "old", "new"],
    ),
    "list_dir": (
        "List the files and folders of a folder inside the project folder.",
        {"path": "Folder path relative to the project folder."},
        ["path"],
    ),
    "make_dir": (
        "Create a folder inside the project folder.",
        {"path": "Folder path relative to the project folder."},
        ["path"],
    ),
    "search_web": (
        "Search the web and return a list of results.",
        {"query": "Search words."},
        ["query"],
    ),
    "fetch_url": (
        "Download a web page and return its text.",
        {"url": "Full http or https address."},
        ["url"],
    ),
}


def build_online_tool_specs(use_file=False, use_web=False):
    """Return OpenAI-style tool definitions for the enabled abilities."""
    names = []
    if use_file:
        names.extend(
            ("read_file", "write_file", "edit_file", "list_dir", "make_dir")
        )
    if use_web:
        names.extend(("search_web", "fetch_url"))
    specs = []
    for name in names:
        desc, properties, required = _ONLINE_TOOL_DEFS[name]
        specs.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": desc,
                    "parameters": {
                        "type": "object",
                        "properties": {
                            k: {"type": "string", "description": v}
                            for k, v in properties.items()
                        },
                        "required": list(required),
                    },
                },
            }
        )
    return specs


def _parse_tool_arguments(raw):
    if isinstance(raw, dict):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _next_tool_index(tool_acc, tc, fn):
    """Pick the slot for a streamed tool call chunk without an index."""
    if not tool_acc:
        return 0
    last = max(tool_acc)
    prev = tool_acc[last]
    call_id = str(tc.get("id") or "")
    name = str(fn.get("name") or "")
    if call_id:
        starts_new = call_id != prev["id"]
    elif name:
        starts_new = prev["arguments"] != "" or (
            prev["name"] != "" and prev["name"] != name
        )
    else:
        starts_new = False
    return last + 1 if starts_new else last


def _normalize_online_tool_call(item, index=1):
    """Turn one API tool call into {id, name, arguments, raw}."""
    if not isinstance(item, dict):
        return None
    fn = item.get("function") if isinstance(item.get("function"), dict) else {}
    name = str(fn.get("name") or item.get("name") or "").strip()
    if not name:
        return None
    raw_args = fn.get("arguments", item.get("arguments", ""))
    if isinstance(raw_args, dict):
        raw_text = json.dumps(raw_args, ensure_ascii=False)
    else:
        raw_text = str(raw_args or "")
    return {
        "id": str(item.get("id") or ("call_%d" % index)),
        "name": name,
        "arguments": _parse_tool_arguments(raw_args),
        "raw": raw_text,
    }


# Last online provider that actually answered (shown in the top bar).
LAST_ONLINE_USED = {"name": "", "model": ""}


def chat_online_fallback(online, messages, cancel_event, max_tokens=512, on_piece=None, tools=None, tool_calls_out=None):
    """Try each enabled provider in file order until one gives an answer."""
    providers = enabled_online_providers(online)
    if not providers:
        return "[خطا: هیچ سرویس آنلاین فعالی در فایل تنظیمات نیست.]"
    errors = []
    for p in providers:
        if cancel_event.is_set():
            return ""
        name = (p.get("name") or p.get("model") or "API").strip()
        calls = []
        answer = ""
        for attempt in (1, 2):
            calls = []
            sent = {"pieces": 0}

            def piece_cb(text):
                sent["pieces"] += 1
                if on_piece:
                    on_piece(text)

            answer = chat_online_messages(
                p, p.get("model"), messages, cancel_event, max_tokens,
                on_piece=piece_cb, tools=tools, tool_calls_out=calls,
            )
            if cancel_event.is_set():
                return ""
            if not _is_online_error(answer) or calls:
                break
            # Retry once on a temporary network error if no text was shown yet.
            # Providers without a key fail over at once to keep the wait short.
            if (
                attempt == 1
                and str(p.get("api_key") or "").strip()
                and sent["pieces"] == 0
                and _is_transient_online_error(answer)
            ):
                continue
            break
        if not _is_online_error(answer) or calls:
            LAST_ONLINE_USED["name"] = name
            LAST_ONLINE_USED["model"] = (p.get("model") or "").strip()
            if tool_calls_out is not None:
                tool_calls_out.extend(calls)
            return answer
        errors.append("%s: %s" % (name, answer or "پاسخ خالی"))
    return (
        "[خطا: هیچ‌کدام از سرویس‌های آنلاین جواب ندادند.]\n"
        + "\n".join(errors[-5:])
    )


def chat_online_once(online, model, prompt, system, cancel_event, max_tokens=512):
    """Send one streaming chat request to an OpenAI-compatible API."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    return chat_online_messages(online, model, messages, cancel_event, max_tokens)


def chat_online_messages(online, model, messages, cancel_event, max_tokens=512, on_piece=None, tools=None, tool_calls_out=None):
    """Send a message list to an OpenAI-compatible API and return the answer."""
    endpoint = online_endpoint((online or {}).get("base_url", ""))
    model = ((online or {}).get("model") or model or "").strip()
    if not endpoint or not model:
        return "[خطا: آدرس API یا نام مدل آنلاین تنظیم نشده است.]"

    body = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }
    if tools:
        body["tools"] = tools
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "text/event-stream",
    }
    api_key = ((online or {}).get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = "Bearer " + api_key

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")

    parts = []
    resp = None
    try:
        resp = _cancellable_urlopen(
            req, _online_timeout(online), cancel_event, context=_ssl_context()
        )
        if resp is None:
            return ""
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype and "event-stream" not in ctype:
            raw = resp.read().decode("utf-8", errors="replace")
            if cancel_event.is_set():
                return ""
            try:
                obj = json.loads(raw)
            except ValueError:
                return "[خطا: پاسخ API قابل خواندن نیست.]"
            if obj.get("error"):
                err = obj["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                return "[خطا: " + str(msg) + "]"
            choices = obj.get("choices") or []
            if choices:
                msg = choices[0].get("message") or {}
                calls = []
                for i, item in enumerate(msg.get("tool_calls") or [], 1):
                    call = _normalize_online_tool_call(item, i)
                    if call:
                        calls.append(call)
                if calls and tool_calls_out is not None:
                    tool_calls_out.extend(calls)
                return _content_text(msg.get("content")).strip()
            return ""

        tool_acc = {}
        for raw in resp:
            if cancel_event.is_set():
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("data:"):
                line = line[5:].strip()
            if line == "[DONE]":
                break
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("error"):
                err = obj["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                return "[خطا: " + str(msg) + "]"
            choices = obj.get("choices") or []
            if not choices:
                continue
            delta = (choices[0] or {}).get("delta") or {}
            piece = _content_text(delta.get("content"))
            if piece:
                parts.append(piece)
                if on_piece:
                    on_piece(piece)
            for tc in delta.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                idx = tc.get("index")
                if not isinstance(idx, int):
                    idx = _next_tool_index(tool_acc, tc, fn)
                acc = tool_acc.setdefault(
                    idx, {"id": "", "name": "", "arguments": ""}
                )
                if tc.get("id") and not acc["id"]:
                    acc["id"] = str(tc["id"])
                name_piece = str(fn.get("name") or "")
                if name_piece:
                    if not acc["name"]:
                        acc["name"] = name_piece
                    elif not acc["name"].endswith(name_piece):
                        acc["name"] += name_piece
                args = fn.get("arguments")
                if isinstance(args, (dict, list)):
                    args = json.dumps(args, ensure_ascii=False)
                if args:
                    acc["arguments"] += str(args)
        if cancel_event.is_set():
            return ""
        if tool_acc and tool_calls_out is not None:
            for i, (_, acc) in enumerate(sorted(tool_acc.items()), 1):
                call = _normalize_online_tool_call(
                    {
                        "id": acc["id"],
                        "function": {
                            "name": acc["name"],
                            "arguments": acc["arguments"],
                        },
                    },
                    i,
                )
                if call:
                    tool_calls_out.append(call)
        return "".join(parts).strip()
    except urllib.error.HTTPError as exc:
        if cancel_event.is_set():
            return ""
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        msg = raw[:300] or str(exc)
        try:
            obj = json.loads(raw)
            err = obj.get("error")
            if isinstance(err, dict):
                msg = err.get("message") or msg
            elif err:
                msg = str(err)
        except Exception:
            pass
        return "[خطا %s: %s]" % (exc.code, msg)
    except Exception as exc:
        if cancel_event.is_set():
            return ""
        return "[خطا: " + str(exc) + "]"
    finally:
        _unregister_response(resp)
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass


def chat_messages(model, messages, cancel_event, max_tokens=512, online=None, on_piece=None, tools=None, tool_calls_out=None):
    """Send a message list to Ollama or an online API. Returns the answer text.

    When on_piece is given, it is called with each new text piece as it arrives.
    For online APIs, tools are API tool definitions and any tool calls are added
    to tool_calls_out.
    """
    if online:
        return chat_online_fallback(
            online, messages, cancel_event, max_tokens, on_piece=on_piece,
            tools=tools, tool_calls_out=tool_calls_out,
        )

    body = {
        "model": model,
        "messages": messages,
        "stream": True,
        "options": {"num_ctx": 4096, "temperature": 0.4, "num_predict": max_tokens},
    }
    if model.lower().startswith("nanbeige"):
        body["think"] = False

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        BASE + "/api/chat",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )

    parts = []
    resp = None
    try:
        resp = _cancellable_urlopen(req, 3600, cancel_event)
        if resp is None:
            return ""
        for raw in resp:
            if cancel_event.is_set():
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("error"):
                return "[خطا: " + str(obj["error"]) + "]"
            piece = (obj.get("message") or {}).get("content") or ""
            if piece:
                parts.append(piece)
                if on_piece:
                    on_piece(piece)
                if obj.get("done"):
                    break
        if cancel_event.is_set():
            return ""
        return "".join(parts).strip()
    except Exception as exc:
        if cancel_event.is_set():
            return ""
        return "[خطا: " + str(exc) + "]"
    finally:
        _unregister_response(resp)
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass


# ---------- tool blocks ----------
def _json_block(raw):
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        return json.loads(raw)
    except ValueError:
        return None


def parse_tool_calls(text):
    """Find file/web tool blocks in model text and return call dicts."""
    calls = []
    for match in TOOL_BLOCK_RE.finditer(text or ""):
        obj = _json_block(match.group(2))
        items = obj if isinstance(obj, list) else [obj]
        for item in items:
            if isinstance(item, dict) and item.get("tool"):
                calls.append(item)
    # Models sometimes write [[FETCH_URL]]{...}[[/FETCH_URL]] instead.
    for match in ALT_TOOL_RE.finditer(text or ""):
        tool = match.group(1).lower()
        raw = match.group(2).strip()
        obj = _json_block(raw)
        if not isinstance(obj, dict):
            obj = {ARG_NAME[tool]: raw} if raw else {}
        obj["tool"] = tool
        calls.append(obj)
    return calls


def strip_tool_blocks(text):
    text = TOOL_BLOCK_RE.sub("", text or "")
    return ALT_TOOL_RE.sub("", text).strip()


def stream_visible_text(raw):
    """Return the part of a streaming reply that can be shown to the user.

    Tool blocks are hidden, including an opening block still being streamed.
    """
    clean = strip_tool_blocks(raw or "")
    pos = clean.rfind("[[")
    if pos != -1:
        clean = clean[:pos]
    return clean.rstrip()


# ---------- file tools ----------

def resolve_tool_path(path, base_dir):
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return ""
    p = os.path.expandvars(os.path.expanduser(p))
    if not os.path.isabs(p):
        p = os.path.join(base_dir, p)
    return os.path.normpath(p)


def _real_path(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def _is_inside(path, base_dir):
    """True only when path (after following links) is inside base_dir."""
    try:
        real = _real_path(path)
        base = _real_path(base_dir)
        return os.path.commonpath([real, base]) == base
    except ValueError:
        return False


def tool_path_error(path, base_dir):
    """Return an error text when a file tool path is not allowed, else None."""
    if not path:
        return "[خطا: مسیر فایل داده نشده است.]"
    real = _real_path(path)
    if real in BLOCKED_FILES:
        return "[خطا: خواندن یا تغییر فایل‌های تنظیمات و تاریخچه مجاز نیست: %s]" % path
    if _is_inside(real, os.path.join(base_dir, BACKUP_DIR_NAME)):
        return "[خطا: دسترسی به پوشهٔ پشتیبان مجاز نیست: %s]" % path
    if not _is_inside(path, base_dir):
        return "[خطا: دسترسی به این مسیر مجاز نیست؛ فقط داخل پوشهٔ کاری (%s) مجاز است: %s]" % (
            base_dir, path,
        )
    return None


def execute_file_tool(call, base_dir):
    """Run one file tool. Returns (ok, message)."""
    tool = str(call.get("tool") or "").strip()
    raw_path = str(call.get("path") or "")
    path = resolve_tool_path(raw_path, base_dir)
    err = tool_path_error(path, base_dir)
    if err:
        return False, err
    try:
        if tool == "read_file":
            if not os.path.isfile(path):
                return False, "[خطا: فایل پیدا نشد: %s]" % path
            if os.path.getsize(path) > MAX_READ_BYTES:
                return False, "[خطا: فایل بزرگ‌تر از حد مجاز است.]"
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            if "\x00" in text:
                return False, "[خطا: این فایل متنی نیست.]"
            clipped = False
            if len(text) > MAX_READ_CHARS:
                text = text[:MAX_READ_CHARS]
                clipped = True
            note = "\n[متن طولانی بود؛ فقط بخش اول آورده شد.]" if clipped else ""
            return True, "محتوای فایل %s:\n%s%s" % (path, text, note)

        if tool == "write_file":
            if "content" not in call:
                return False, "[خطا: محتوای فایل (content) داده نشده است.]"
            content = call.get("content")
            content = "" if content is None else str(content)
            if len(content) > MAX_WRITE_CHARS:
                return False, "[خطا: محتوا بیش از حد طولانی است.]"
            _, err = backup_before_change(path, tool, base_dir)
            if err:
                return False, err
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
            return True, "فایل نوشته شد: %s (%d کاراکتر)" % (path, len(content))

        if tool == "edit_file":
            old = call.get("old")
            new = call.get("new")
            if old is None or new is None:
                return False, "[خطا: متن قدیمی (old) و متن جدید (new) لازم است.]"
            old, new = str(old), str(new)
            if not old:
                return False, "[خطا: متن قدیمی خالی است.]"
            if not os.path.isfile(path):
                return False, "[خطا: فایل پیدا نشد: %s]" % path
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
            if old not in text:
                return False, "[خطا: متن قدیمی در فایل پیدا نشد.]"
            text = text.replace(old, new, 1)
            _, err = backup_before_change(path, tool, base_dir)
            if err:
                return False, err
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(text)
            return True, "فایل ویرایش شد: %s" % path

        if tool == "list_dir":
            if not os.path.isdir(path):
                return False, "[خطا: پوشه پیدا نشد: %s]" % path
            names = sorted(os.listdir(path))
            lines = []
            for name in names[:200]:
                full = os.path.join(path, name)
                lines.append(name + ("/" if os.path.isdir(full) else ""))
            more = "\n..." if len(names) > 200 else ""
            return True, "لیست پوشه %s:\n%s%s" % (path, "\n".join(lines) or "(خالی)", more)

        if tool == "make_dir":
            os.makedirs(path, exist_ok=True)
            return True, "پوشه ساخته شد: %s" % path

        return False, "[خطا: ابزار ناشناخته: %s]" % tool
    except Exception as exc:
        return False, "[خطا: %s]" % exc


APPROVAL_MAX_CHARS = 300
APPROVAL_MAX_LINES = 6


def _preview_text(text, limit=APPROVAL_MAX_CHARS):
    text = str(text or "").strip()
    if not text:
        return "(خالی)"
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n... (بقیهٔ متن نمایش داده نشد)"


def _change_preview(old_text, new_text, max_lines=APPROVAL_MAX_LINES):
    """Short diff lines (- old, + new) for a file overwrite."""
    diff = difflib.unified_diff(
        str(old_text or "").splitlines(), str(new_text or "").splitlines(),
        lineterm="", n=0,
    )
    lines = [
        line for line in diff
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    if not lines:
        return ""
    shown = lines[:max_lines]
    if len(lines) > max_lines:
        shown.append("... (%d خط تغییر دیگر)" % (len(lines) - max_lines))
    return "\n".join(shown)


def approval_detail(tool, path, call):
    """Text shown in the approval window about what will change."""
    if tool == "write_file":
        content = call.get("content")
        content = "" if content is None else str(content)
        detail = "حجم محتوا: %d کاراکتر" % len(content)
        if os.path.isfile(path):
            detail += "\nاین فایل وجود دارد و جایگزین می‌شود."
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    old = f.read()
            except OSError:
                old = ""
            preview = _change_preview(old, content)
            if preview:
                detail += "\nتغییرها (- قدیم، + جدید):\n" + preview
            elif old == content:
                detail += "\nمحتوا تغییری ندارد."
            else:
                detail += "\nپیش‌نمایش محتوای جدید:\n" + _preview_text(content)
        else:
            detail += "\nفایل جدید ساخته می‌شود."
            if content.strip():
                detail += "\nپیش‌نمایش محتوا:\n" + _preview_text(content)
        return detail
    old = str(call.get("old") or "")
    new = str(call.get("new") or "")
    detail = "تغییر متن: %d کاراکتر به %d کاراکتر" % (len(old), len(new))
    detail += "\nمتن قدیم (-):\n" + _preview_text(old)
    detail += "\nمتن جدید (+):\n" + _preview_text(new)
    return detail


# ---------- backups ----------
def _backup_root(base_dir):
    return os.path.join(base_dir, BACKUP_DIR_NAME)


def _load_backup_index(base_dir):
    data = _read_json(os.path.join(_backup_root(base_dir), BACKUP_INDEX_NAME), [])
    return data if isinstance(data, list) else []


def _save_backup_index(base_dir, entries):
    root = _backup_root(base_dir)
    os.makedirs(root, exist_ok=True)
    if not _write_json(os.path.join(root, BACKUP_INDEX_NAME), entries):
        raise OSError("ذخیرهٔ فهرست پشتیبان ناموفق بود.")


def backup_before_change(path, tool, base_dir):
    """Save the current file before it is written or edited.

    Returns (entry, error). When error is set, the change must not happen.
    """
    entry = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tool": tool,
        "path": os.path.abspath(path),
        "existed": False,
        "backup": None,
    }
    try:
        root = _backup_root(base_dir)
        os.makedirs(root, exist_ok=True)
        entries = _load_backup_index(base_dir)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                raw = f.read()
            name = "%d_%s" % (time.time_ns(), os.path.basename(path))
            with open(os.path.join(root, name), "wb") as f:
                f.write(raw)
            entry["existed"] = True
            entry["backup"] = name
        entries.append(entry)
        _save_backup_index(base_dir, entries)
        return entry, None
    except Exception as exc:
        return None, "[خطا: گرفتن نسخهٔ پشتیبان ناموفق بود؛ فایل تغییر نکرد: %s]" % exc


def restore_last_change(base_dir):
    """Undo the most recent write/edit. Returns (ok, message)."""
    entries = _load_backup_index(base_dir)
    if not entries:
        return False, "تغییری برای بازگرداندن نیست."
    entry = entries[-1]
    path = str(entry.get("path") or "")
    err = tool_path_error(path, base_dir)
    if err:
        return False, err
    try:
        if entry.get("existed"):
            name = str(entry.get("backup") or "")
            if not name or "/" in name or "\\" in name or os.path.basename(name) != name:
                return False, "[خطا: نام فایل پشتیبان نامعتبر است.]"
            backup_path = os.path.join(_backup_root(base_dir), name)
            if not os.path.isfile(backup_path):
                return False, "[خطا: فایل پشتیبان پیدا نشد: %s]" % name
            with open(backup_path, "rb") as f:
                raw = f.read()
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(path, "wb") as f:
                f.write(raw)
        elif os.path.isfile(path):
            os.remove(path)
    except Exception as exc:
        return False, "[خطا: بازگردانی ناموفق بود: %s]" % exc
    entries.pop()
    try:
        _save_backup_index(base_dir, entries)
    except Exception:
        pass
    return True, "آخرین تغییر بازگردانده شد: %s" % path


# ---------- web tools ----------
def _http_get(url, timeout=20, cancel_event=None):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
            "Accept-Language": "fa,en;q=0.8",
        },
    )
    resp = _cancellable_urlopen(req, timeout, cancel_event, context=_ssl_context())
    if resp is None:
        return ""
    try:
        return resp.read(800000).decode("utf-8", errors="replace")
    finally:
        _unregister_response(resp)
        _close_response(resp)


def _strip_html(text):
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text or "")
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _search_web(query, cancel_event=None):
    """Search Bing (RSS output, no key) and return numbered results."""
    url = "https://www.bing.com/search?format=rss&q=" + urllib.parse.quote_plus(query)
    root = ET.fromstring(_http_get(url, cancel_event=cancel_event))
    lines = []
    for i, item in enumerate(root.findall(".//item")[:8], 1):
        title = _strip_html(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = _strip_html(item.findtext("description") or "")[:250]
        lines.append("%d. %s\n   %s\n   %s" % (i, title, link, desc))
    if not lines:
        return "نتیجه‌ای برای «%s» پیدا نشد." % query
    return "نتیجه‌های جست‌وجوی «%s»:\n%s" % (query, "\n".join(lines))


def _fetch_url(url, cancel_event=None):
    """Download a page and return its text."""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    raw = _http_get(url, cancel_event=cancel_event)
    head = raw[:3000].lower()
    text = _strip_html(raw) if ("<html" in head or "<body" in head) else raw.strip()
    return text[:MAX_WEB_CHARS] or "(صفحه متنی نداشت)"


def execute_web_tool(call, cancel_event=None):
    """Run one web tool. Returns (ok, message)."""
    tool = str(call.get("tool") or "").strip()
    target = str(call.get("url") or call.get("query") or "").strip()
    if not target:
        return False, "[خطا: نشانی یا عبارت جست‌وجو داده نشده است.]"
    if tool == "fetch_url" and "://" in target and not re.match(r"^https?://", target, re.I):
        return False, "[خطا: فقط نشانی http و https مجاز است.]"
    try:
        if tool == "search_web":
            return True, _search_web(target, cancel_event)
        if tool == "fetch_url":
            return True, "محتوای صفحه %s:\n%s" % (target, _fetch_url(target, cancel_event))
        return False, "[خطا: ابزار وب ناشناخته: %s]" % tool
    except Exception as exc:
        return False, "[خطا: %s]" % exc


# ---------- simple / analysis decision ----------
def _normalize(text):
    text = text.replace("ي", "ی").replace("ك", "ک").replace("‌", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_MATH_RE = re.compile(r"^[0-9\s\+\-\*/×÷xX^().=%؟?]+$")

# Words that can start a request but do not change its meaning.
_OPENER_RE = re.compile(
    r"^(?:سلام|درود|صبح بخیر|عصر بخیر|شب بخیر|روز بخیر|وقت بخیر|مراحب|"
    r"لطفا|لطفاً|میشه|میتونی|میتوانی|ببخشید|ببخشین|hello|hi|thanks)"
    r"[\s،,\.!؟?:؛;]*"
)

# Small talk phrases: if only these remain, answer directly.
_SMALLTALK_PHRASES = tuple(sorted((
    "سلام علیکم", "علیکم السلام", "سلامت باشی", "خسته نباشید", "خسته نباشی",
    "حال شما چطور است", "حال شما چطوره", "حالتون چطوره", "حالت چطوره", "وقتت بخیر",
    "وقت بخیر", "صبح بخیر", "عصر بخیر", "شب بخیر", "روز بخیر", "خبر خاصی نیست",
    "خبری نیست", "چه خبرا", "چه خبر", "خیلی ممنون", "خیلی متشکرم", "تشکر میکنم",
    "تشکر می کنم", "بد نیستم", "بد نیست", "چطورید", "چطورین", "سلام", "درود",
    "خوبیم", "خوبید", "خوبم", "خوبی", "چطوری", "چطوره", "ممنونم", "ممنون",
    "مرسی", "متشکرم", "تشکر", "خداحافظ", "بای", "فعلا", "تا بعد", "مراحب",
    "قربانت", "چاکریم", "hello", "hi", "thanks", "thank you", "thankyou",
), key=len, reverse=True))

# Clear requests for analysis, planning, or building something.
_OBJECT_NOUN = (
    r"(?:مقاله|تحقیق|پروژه|گزارش|کد(?:ش|م|ت|مان|تان|شان)?(?!\w)|برنامه|اسکریپت|"
    r"تابع|کلاس|الگوریتم|دیتابیس|پایگاه\s*داده|وب\s*سایت|وبسایت|سایت|اپلیکیشن|"
    r"پلاگین|ماژول)"
)
_BUILD_VERB = (
    r"(?:بنویس|بساز|درست\s*کن|طراحی\s*کن|پیاده\s*(?:سازی\s*)?کن|توسعه\s*بده|"
    r"بچین|بریز)"
)
_STRONG_PATTERNS = (
    re.compile(
        r"(?:تحلیل|آنالیز|بررسی|مقایسه|ارزیابی|نقد|جمع\s*بندی|دسته\s*بندی)\s*"
        r"(?:کن|کنید|کنی|بکن|بکنید|بکنی)"
    ),
    re.compile(
        r"(?:برنامه\s*ریزی|طرح\s*ریزی|نقشه\s*راه)\s*"
        r"(?:کن|کنید|کنی|بکن|بکنید|کنم)"
    ),
    re.compile(
        r"(?:طراحی|پیاده\s*(?:سازی)?|توسعه|ساخت|ایجاد)\s*"
        r"(?:کن|کنید|کنی|بکن|بکنید|بده|بدهید)"
    ),
    re.compile(
        r"(?:دیباگ|رفع\s*خطا|رفع\s*مشکل|اصلاح)\s*(?:کن|کنید|کنی|بکن|بکنید)"
    ),
    re.compile(r"(?:اثبات|استدلال)\s*(?:کن|کنید|کنی|بکن)"),
    re.compile(
        r"مرحله\s*به\s*مرحله|گام\s*به\s*گام|به\s*مراحل\s*(?:کوچک|جداگانه|ریز)|"
        r"مرحله\s*بندی\s*(?:کن|کنید)"
    ),
    re.compile(
        r"مراحل.{0,50}(?:را\s+)?(?:بنویس|توضیح\s*بده|بگو|انجام\s*بده|اجرا\s*کن|"
        r"برنامه\s*ریزی\s*کن)"
    ),
    re.compile(
        r"(?:به\s+)?چند\s*(?:بخش|قسمت)\s*(?:تقسیم\s*کن|بنویس|توضیح\s*بده|"
        r"بررسی\s*کن|تجزیه\s*کن)"
    ),
    re.compile(_OBJECT_NOUN + r".{0,60}" + _BUILD_VERB),
    re.compile(_BUILD_VERB + r".{0,40}" + _OBJECT_NOUN),
    re.compile(
        r"(?:توضیح|شرح|آموزش|راهنما).{0,15}(?:کامل|جامع|تفصیلی|مرحله\s*به\s*مرحله)|"
        r"(?:کامل|جامع|تفصیلی|مفصل).{0,15}(?:توضیح|شرح)\s*(?:بده|بدی|بدهید)?"
    ),
    re.compile(r"آموزش\s*(?:بده|بدهید|بدهی)"),
    re.compile(r"راه\s*حل\s*(?:بده|بدهید|بدهی)|راهکار\s*(?:بده|بدهید|بدهی)"),
    re.compile(
        r"(?:چطور|چگونه|چجوری|از\s*کجا).{0,50}(?:بنویسم|بسازم|درست\s*کنم|"
        r"انجام\s*(?:بدم|دهم|بدهم)|پیاده\s*(?:سازی\s*)?کنم|راه\s*اندازی\s*کنم|"
        r"برنامه\s*ریزی\s*کنم|تحلیل\s*کنم|مقایسه\s*کنم|رفع\s*کنم|طراحی\s*کنم|"
        r"بچینم|حل\s*کنم|حلش\s*کنم)"
    ),
    re.compile(
        r"(?:متن|پاسخ|توضیح|مقاله|داستان|مطلب)\s*(?:کامل|بلند|جامع|مفصل)"
        r".{0,30}(?:بنویس|بده|بدهید)"
    ),
    re.compile(
        r"(?:بنویس|بده|بدهید).{0,30}(?:متن|مقاله|داستان|مطلب)\s*"
        r"(?:کامل|بلند|جامع|مفصل)"
    ),
    re.compile(
        r"(?:برنامه|نقشه)\s*(?:سفر|تمرین|مطالعه|درسی|کاری|روزه|هفتگی|ماهانه|"
        r"پروژه|کسب\s*و\s*کار).{0,50}(?:بچین|بنویس|طراحی\s*کن|بده|بدهید|بریز|"
        r"برنامه\s*ریزی\s*کن)"
    ),
)

_SIMPLE_TAIL_RE = re.compile(
    r"(?:چیست|چیه|کیه|کیست|کجاست|چقدر|چند\s*است|چند\s*میشه)\s*[؟?]?$"
)
_PLAN_TITLE_RE = re.compile(
    r"^(?:برنامه\s*ریزی|برنامه|نقشه\s*راه)\s+(?:برای\s+)?"
    r"(?:سفر|تمرین|مطالعه|درسی|کاری|روزه|هفتگی|ماهانه|پروژه|کسب\s*و\s*کار)"
)

# Request verbs used to spot two-part requests such as "توضیح بده و مثال بزن".
# Optional enclitic (ش / اش / م ...) lets forms like "ترجمه‌اش کن" match too.
_E = r"(?:\s?(?:ش|اش|م|ام|ت|ات|مان|تان|شان))?"
_REQUEST_VERB_RE = re.compile(
    r"بنویس|بساز|درست\s*کن|توضیح" + _E + r"\s*بد|شرح" + _E + r"\s*بد|"
    r"مثال\s*بز|خلاصه" + _E + r"\s*کن|ترجمه" + _E + r"\s*کن|"
    r"حل" + _E + r"\s*کن|بررسی" + _E + r"\s*کن|تحلیل" + _E + r"\s*کن|"
    r"مقایسه" + _E + r"\s*کن|ارزیابی" + _E + r"\s*کن|نقد" + _E + r"\s*کن|"
    r"لیست" + _E + r"\s*کن|فهرست" + _E + r"\s*کن|نام\s*ببر|بیان\s*کن|"
    r"بگو|بگی|بگویی|بگویید|بگوییم|"
    r"پیاده\s*(?:سازی\s*)?کن|طراحی\s*کن|دیباگ\s*کن|اصلاح\s*کن|رفع" + _E + r"\s*کن|"
    r"پیشنهاد\s*بد|راه\s*حل\s*بد|راهکار\s*بد|تحقیق\s*کن|جمع\s*بندی\s*کن|"
    r"دسته\s*بندی\s*کن|پیدا\s*کن|نشان\s*بده|بچین|برنامه\s*ریزی\s*کن|"
    r"ادامه\s*بده|بازنویسی\s*کن|تست\s*کن|چک\s*کن|لیست\s*بده|فهرست\s*بده|"
    r"تقسیم\s*کن"
)

# Question words used to count separate questions in one message.
_QUESTION_MARKER_RE = re.compile(
    r"چرا|چگونه|چطور|چجوری|چیست|چیه|کجاست|کیست|کیه|چقدر|کدام|از\s*کجا|کجا|"
    r"چند\s*است|چند\s*میشه|چند\s*می\s*شود|چه\s*فرقی|"
    r"(?<!\w)چه(?!\w)|(?<!\w)چی(?!\w)|(?<!\w)چند(?!\w)|(?<!\w)کی(?!\w)|آیا"
)

_PART_CONNECTORS = (
    "و همچنین", "همچنین", "علاوه بر", "به علاوه", "در ضمن", "از طرفی",
    "از سوی دیگر", "از یک طرف", "از طرف دیگر", "و بعد", "بعدش", "بعد از آن",
    "سپس", "در ادامه", "در نهایت", "در آخر", "و در آخر", "یکی اینکه",
    "دیگر اینکه", "در مرحله بعد",
)


def _strip_openers(text):
    t = text.strip()
    while True:
        m = _OPENER_RE.match(t)
        if not m:
            break
        rest = t[m.end():].strip()
        if rest == t:
            break
        t = rest
    return t


def _is_smalltalk_only(text):
    t = _normalize(text)
    for phrase in _SMALLTALK_PHRASES:
        t = t.replace(phrase, " ")
    t = re.sub(r"[،,\.!؟?؛;:…\-\(\)\[\]\"'«»]+", " ", t)
    t = re.sub(r"(?<!\w)(?:و|تو|از|به|با|من|ما|هم)(?!\w)", " ", t)
    return not t.strip()


def needs_analysis(text):
    """True only when the message needs analysis / step-by-step work.

    Short single questions go direct by default. Steps mode is used for clear
    analysis/build/plan requests and for multi-part messages.
    """
    raw = text or ""
    norm = _normalize(raw)
    if not norm:
        return False

    core = _strip_openers(norm)
    if not core or _is_smalltalk_only(core):
        return False

    # Pure math expression: answer directly.
    if _MATH_RE.match(core.translate(_PERSIAN_DIGITS)):
        return False

    # 1) Clear analysis, planning, or build requests (even when short).
    for pattern in _STRONG_PATTERNS:
        if pattern.search(core):
            return True
    if _PLAN_TITLE_RE.match(core) and not _SIMPLE_TAIL_RE.search(core):
        return True

    # 2) Multi-part detection: lists, numbered items, connectors, many verbs/questions.
    raw_lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(raw_lines) >= 2:
        return True
    if len(re.findall(r"(?m)^\s*(?:\d+[\.\)]|[۱-۹][\.\)]|[-*•])\s+\S", raw)) >= 2:
        return True
    if len(re.findall(r"(?:^|\s)(?:\d+[\)]|[0-9]+[\.]\s|[۱-۹][\)]|[۱-۹][\.]\s)\s*\S", core)) >= 2:
        return True

    sentences = [
        s.strip()
        for s in re.split(r"[.!؟?\n]+", core)
        if s.strip() and not _is_smalltalk_only(s)
    ]
    req_verbs = _REQUEST_VERB_RE.findall(core)
    questions = _QUESTION_MARKER_RE.findall(core)

    if len(req_verbs) >= 2:
        return True
    if len(questions) >= 2:
        return True
    if core.count("؟") + core.count("?") >= 2:
        return True
    if core.count("؛") >= 1:
        return True
    if len(core) > 25 and any(conn in core for conn in _PART_CONNECTORS):
        return True
    if re.search(r"(?<!\w)اول(?!\w).{0,80}(?<!\w)(?:بعد|دوم|سپس)(?!\w)", core):
        return True
    if re.search(r"(?<!\w)یکی(?!\w).{0,80}(?<!\w)دیگری(?!\w)", core):
        return True
    if re.search(r"(?:^|\s)هم\s+.{1,60}\s+هم(?:\s|$)", core):
        return True

    # Two sentences with a request and a question, or more than one unclear part.
    if len(sentences) >= 2 and (
        len(req_verbs) >= 2
        or (req_verbs and questions)
        or len(questions) >= 2
        or len(core) > 100
    ):
        return True

    # 3) Long requests: likely need analysis; short single questions stay direct.
    if len(core) > 120:
        return True

    return False


def parse_steps(text):
    steps = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^\d+[\.\)\:]\s*(.+)$", line)
        if m:
            steps.append(m.group(1).strip())
            continue
        m = re.match(r"^[-*•]\s+(.+)$", line)
        if m:
            steps.append(m.group(1).strip())
            continue
        m = re.match(r"^(?:مرحله|گام|قدم|STEP|Step)\s*\d*[\.\:\)]?\s*(.+)$", line)
        if m:
            steps.append(m.group(1).strip())
            continue
    if not steps:
        whole = (text or "").strip()
        if whole:
            steps.append(whole)
    return steps


# ---------- json files ----------
def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


# ---------- skills ----------
def read_skills():
    """Return skill name -> text for .md and .txt files in SKILLS_DIR."""
    try:
        os.makedirs(SKILLS_DIR, exist_ok=True)
        names = sorted(os.listdir(SKILLS_DIR))
    except OSError:
        return {}
    out = {}
    for fname in names:
        base, ext = os.path.splitext(fname)
        path = os.path.join(SKILLS_DIR, fname)
        if ext.lower() not in (".md", ".txt") or not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                text = f.read().strip()
        except OSError:
            continue
        if text:
            out[base] = text
    return out


def load_enabled_skills():
    data = _read_json(SKILLS_CONFIG_PATH, [])
    if not isinstance(data, list):
        return set()
    return {str(x) for x in data if isinstance(x, str)}


def save_enabled_skills(names):
    return _write_json(SKILLS_CONFIG_PATH, sorted(set(names)))


def active_skills_text():
    """Return the text of enabled skills for the system prompt."""
    enabled = load_enabled_skills()
    parts = [
        "### مهارت: %s\n%s" % (name, text)
        for name, text in read_skills().items()
        if name in enabled
    ]
    return "\n\n".join(parts)


# ---------- chat memory ----------
MAX_HISTORY_STORED = 200
MAX_HISTORY_SEND = 10
MAX_HISTORY_CHARS = 6000


def clean_history(items):
    out = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            out.append({"role": role, "content": content})
    return out[-MAX_HISTORY_STORED:]


def load_history():
    return clean_history(_read_json(HISTORY_PATH, []))


def save_history(history):
    return _write_json(HISTORY_PATH, clean_history(history))


def history_for_model(history):
    """Return the recent history that fits in the model context."""
    out = []
    total = 0
    for item in reversed(history or []):
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if len(out) >= MAX_HISTORY_SEND:
            break
        if out and total + len(content) > MAX_HISTORY_CHARS:
            break
        content = content[:MAX_HISTORY_CHARS]
        out.append({"role": role, "content": content})
        total += len(content)
    out.reverse()
    return out


def build_messages(system, prompt, history=None):
    """Build a request message list: system + old chat + new user message."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.extend(history or [])
    messages.append({"role": "user", "content": prompt})
    return messages


# ---------- UI ----------
STEP_STYLES = {
    "pending": ("• ", "#9ca3af"),
    "running": ("▶ ", "#d97706"),
    "done": ("✔ ", "#16a34a"),
    "error": ("✖ ", "#dc2626"),
}


class EditorApp:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.cancel_event = threading.Event()
        self.online_config = load_online_config()
        self.history = load_history()

        root.title("چت + مراحل کار - Ollama")
        root.geometry("1000x650")
        root.minsize(640, 460)
        self._local_model = ""

        self._build_ui()
        self._load_models()
        self._render_history()
        if self.online_var.get():
            self._set_status("آماده - آنلاین", "#006400")
        self.input_text.focus_set()

    def _render_history(self):
        """Draw old messages in small batches so the window never freezes."""
        items = list(self.history)

        def step(start=0):
            if start >= len(items):
                self._append_welcome()
                return
            for item in items[start:start + 8]:
                role = "شما" if item.get("role") == "user" else "مدل"
                self.append_chat(role, item.get("content", ""))
            self.root.after(1, lambda: step(start + 8))

        if not items:
            self._append_welcome()
        else:
            self.root.after(1, step)

    def _append_welcome(self):
        self.append_chat(
            "مدل",
            "سلام! من دستیار شما هستم. سوال‌های ساده را مستقیم جواب می‌دهم؛ "
            "فقط وقتی سوال نیاز به تحلیل داشته باشد آن را به مراحل کوچک تقسیم می‌کنم. "
            "پیام‌های قبلی ذخیره می‌شوند تا در گفتگوهای بعدی به خاطر بمانند. "
            "برای استفاده از هوش مصنوعی آنلاین، «تنظیمات API» را بزنید. "
            "برای توقف، دکمه «توقف» را بزنید.",
        )

    def on_new_chat(self):
        if self.busy:
            return "break"
        if not messagebox.askyesno(
            "گفتگوی جدید",
            "گفتگوی فعلی و حافظهٔ آن پاک شود؟",
            parent=self.root,
        ):
            return "break"
        self.history = []
        save_history(self.history)
        for widget in self._chat_inner.winfo_children():
            widget.destroy()
        self._chat_wrap_labels = []
        self.clear_steps()
        self.chat_canvas.update_idletasks()
        self.chat_canvas.configure(
            scrollregion=self.chat_canvas.bbox("all") or (0, 0, 0, 0)
        )
        self.chat_canvas.yview_moveto(0.0)
        self._append_welcome()
        return "break"

    # ----- layout -----
    def _build_ui(self):
        # top bar: active model label + options + status
        top = tk.Frame(self.root, bg="#ffffff", height=46)
        top.pack(side="top", fill="x")
        top.pack_propagate(False)

        self.active_model_label = tk.Label(
            top,
            text="مدل اکتیو: -",
            bg="#ffffff",
            fg="#111827",
            font=("Tahoma", 10, "bold"),
            anchor="e",
        )
        self.active_model_label.pack(side="right", padx=(14, 6))

        bar_btn = dict(
            font=("Tahoma", 9),
            bg="#f3f4f6",
            fg="#111827",
            activebackground="#e5e7eb",
            activeforeground="#111827",
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            cursor="hand2",
        )
        bar_check = dict(
            bg="#ffffff",
            activebackground="#ffffff",
            fg="#374151",
            selectcolor="#ffffff",
            font=("Tahoma", 9),
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )

        online_ready = bool(
            self.online_config.get("use_online")
            and self._online_config_complete()
        )
        self.online_var = tk.BooleanVar(value=online_ready)
        self.online_btn = tk.Button(
            top,
            text="تنظیمات API",
            command=self.open_online_settings,
            **bar_btn,
        )
        self.online_btn.pack(side="right", padx=(4, 2), pady=8)
        self.online_check = tk.Checkbutton(
            top,
            text="استفاده از AI آنلاین",
            variable=self.online_var,
            command=self._on_toggle_online,
            **bar_check,
        )
        self.online_check.pack(side="right", padx=(2, 4), pady=8)
        self.skills_btn = tk.Button(
            top,
            text="مهارت‌ها",
            command=self.open_skills_dialog,
            **bar_btn,
        )
        self.skills_btn.pack(side="right", padx=(4, 2), pady=8)

        self.restore_btn = tk.Button(
            top,
            text="بازگرداندن آخرین تغییر",
            command=self.on_restore_last_change,
            **bar_btn,
        )
        self.restore_btn.pack(side="right", padx=(4, 2), pady=8)

        self.file_access_var = tk.BooleanVar(value=False)
        self.file_access_check = tk.Checkbutton(
            top,
            text="اجازه دسترسی به فایل‌ها",
            variable=self.file_access_var,
            command=self._on_toggle_file_access,
            **bar_check,
        )
        self.file_access_check.pack(side="right", padx=(2, 4), pady=8)

        self.web_access_var = tk.BooleanVar(value=False)
        self.web_access_check = tk.Checkbutton(
            top,
            text="اجازه دسترسی به وب",
            variable=self.web_access_var,
            command=self._on_toggle_web_access,
            **bar_check,
        )
        self.web_access_check.pack(side="right", padx=(2, 4), pady=8)

        self.status_label = tk.Label(
            top,
            text="آماده",
            fg="#16a34a",
            bg="#ffffff",
            font=("Tahoma", 9, "bold"),
        )
        self.status_label.pack(side="left", padx=14)
        tk.Frame(self.root, bg="#e5e7eb", height=1).pack(side="top", fill="x")

        # bottom input area
        tk.Frame(self.root, bg="#e5e7eb", height=1).pack(side="bottom", fill="x")
        input_frame = tk.Frame(self.root, height=84, bg="#ffffff")
        input_frame.pack(side="bottom", fill="x", padx=10, pady=(8, 10))
        input_frame.pack_propagate(False)

        self.btn_send = tk.Button(
            input_frame,
            text="ارسال",
            width=8,
            font=("Tahoma", 10, "bold"),
            bg="#4f46e5",
            fg="#ffffff",
            activebackground="#4338ca",
            activeforeground="#ffffff",
            disabledforeground="#c7d2fe",
            relief="flat",
            bd=0,
            cursor="hand2",
            command=self.send_chat,
        )
        self.btn_send.pack(side="left", fill="y")

        self.btn_stop = tk.Button(
            input_frame,
            text="توقف",
            width=7,
            font=("Tahoma", 10, "bold"),
            bg="#fee2e2",
            fg="#b91c1c",
            activebackground="#fecaca",
            activeforeground="#b91c1c",
            disabledforeground="#fca5a5",
            relief="flat",
            bd=0,
            cursor="hand2",
            state="disabled",
            command=self.stop,
        )
        self.btn_stop.pack(side="left", fill="y", padx=(6, 0))

        tk.Label(
            input_frame,
            text="مدل:",
            bg="#ffffff",
            fg="#374151",
            font=("Tahoma", 9),
        ).pack(side="right", padx=(8, 2))
        self.model_var = tk.StringVar()
        try:
            self.model_combo = ttk.Combobox(
                input_frame,
                textvariable=self.model_var,
                state="readonly",
                width=24,
                font=("Tahoma", 9),
                justify="right",
            )
        except tk.TclError:
            self.model_combo = ttk.Combobox(
                input_frame,
                textvariable=self.model_var,
                state="readonly",
                width=24,
                font=("Tahoma", 9),
            )
        self.model_combo.pack(side="right", padx=(0, 8))
        self.model_combo.bind("<<ComboboxSelected>>", self._on_model_selected)

        input_box_frame = tk.Frame(input_frame)
        input_box_frame.pack(side="left", fill="both", expand=True, padx=(6, 0))

        self.input_text = tk.Text(
            input_box_frame,
            height=4,
            font=("Tahoma", 11),
            wrap="word",
            undo=True,
            bg="#ffffff",
            fg="#111827",
            relief="solid",
            bd=1,
            highlightthickness=0,
            padx=8,
            pady=6,
        )
        input_sb = ttk.Scrollbar(
            input_box_frame, orient="vertical", command=self.input_text.yview
        )
        self.input_text.configure(yscrollcommand=input_sb.set)
        input_sb.pack(side="right", fill="y")
        self.input_text.pack(side="left", fill="both", expand=True)

        self.input_text.tag_configure("rtl", justify="right")
        self.input_text.tag_add("rtl", "1.0", "end")
        self.input_text.bind("<KeyPress>", self._on_input_key, add="+")
        self.input_text.bind("<KeyRelease>", self._keep_input_rtl, add="+")
        self.input_text.bind("<Return>", self._on_enter)
        # Paste/Copy/Cut: this Tk build has no Ctrl+V binding, so bind them directly.
        self._last_paste = (0.0, "")
        for seq in (
            "<<Paste>>", "<Control-v>", "<Control-Key-v>", "<Control-V>",
            "<Shift-Insert>", "<Control-Insert>",
        ):
            self.input_text.bind(seq, self._on_paste)
        self.input_text.bind("<Control-c>", lambda e: self.input_text.event_generate("<<Copy>>"))
        self.input_text.bind("<Control-x>", lambda e: self.input_text.event_generate("<<Cut>>"))
        self.input_text.bind("<Control-a>", self._select_all_input)
        self.input_menu = tk.Menu(self.input_text, tearoff=0)
        self.input_menu.add_command(label="چسباندن", command=self._on_paste)
        self.input_menu.add_command(
            label="کپی", command=lambda: self.input_text.event_generate("<<Copy>>")
        )
        self.input_menu.add_command(
            label="برش", command=lambda: self.input_text.event_generate("<<Cut>>")
        )
        self.input_menu.add_command(label="انتخاب همه", command=self._select_all_input)
        self.input_text.bind("<Button-3>", self._show_input_menu)

        # main split: steps (left) + chat (right)
        self.paned = tk.PanedWindow(
            self.root,
            orient=tk.HORIZONTAL,
            sashrelief=tk.FLAT,
            sashwidth=5,
            bg="#e5e7eb",
            bd=0,
        )
        self.paned.pack(fill="both", expand=True)

        # steps panel
        self.steps_panel = tk.Frame(self.paned, bg="#fafafa")
        steps_header = tk.Frame(self.steps_panel, bg="#fafafa")
        steps_header.pack(side="top", fill="x", padx=12, pady=(8, 4))
        tk.Label(
            steps_header,
            text="مراحل کار",
            bg="#fafafa",
            fg="#111827",
            font=("Tahoma", 10, "bold"),
            anchor="e",
        ).pack(side="right")

        steps_text_frame = tk.Frame(self.steps_panel, bg="#fafafa")
        steps_text_frame.pack(side="top", fill="both", expand=True)
        self.steps_text = tk.Text(
            steps_text_frame,
            font=("Tahoma", 9),
            wrap="word",
            bg="#fafafa",
            fg="#374151",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=4,
            spacing1=3,
            spacing3=3,
            cursor="arrow",
            state="disabled",
        )
        steps_sb = ttk.Scrollbar(
            steps_text_frame, orient="vertical", command=self.steps_text.yview
        )
        self.steps_text.configure(yscrollcommand=steps_sb.set)
        steps_sb.pack(side="right", fill="y")
        self.steps_text.pack(side="left", fill="both", expand=True)
        for status, (_, color) in STEP_STYLES.items():
            self.steps_text.tag_configure(
                status, foreground=color, font=("Tahoma", 9, "bold"), justify="right"
            )

        # chat panel
        self.chat_panel = tk.Frame(self.paned, bg="#ffffff")
        header = tk.Frame(self.chat_panel, bg="#ffffff")
        header.pack(side="top", fill="x", padx=14, pady=(6, 4))
        tk.Label(
            header,
            text="گفتگو",
            bg="#ffffff",
            fg="#111827",
            font=("Tahoma", 10, "bold"),
            anchor="e",
        ).pack(side="right")
        self.new_chat_btn = tk.Button(
            header,
            text="گفتگوی جدید",
            command=self.on_new_chat,
            **bar_btn,
        )
        self.new_chat_btn.pack(side="left")

        chat_body = tk.Frame(self.chat_panel, bg="#ffffff")
        chat_body.pack(side="top", fill="both", expand=True)
        self.chat_canvas = tk.Canvas(
            chat_body, bg="#ffffff", highlightthickness=0, bd=0
        )
        chat_sb = ttk.Scrollbar(
            chat_body, orient="vertical", command=self.chat_canvas.yview
        )
        self.chat_canvas.configure(yscrollcommand=chat_sb.set)
        chat_sb.pack(side="right", fill="y")
        self.chat_canvas.pack(side="left", fill="both", expand=True)

        self._chat_inner = tk.Frame(self.chat_canvas, bg="#ffffff")
        self._chat_window = self.chat_canvas.create_window(
            (0, 0), window=self._chat_inner, anchor="nw"
        )
        self._chat_inner.bind("<Configure>", self._on_chat_inner_configure)
        self.chat_canvas.bind("<Configure>", self._on_chat_canvas_configure)
        self._chat_wrap_labels = []
        self._chat_width = 600
        self._bind_chat_wheel(self.chat_canvas)
        self._bind_chat_wheel(self._chat_inner)

        self.paned.add(self.steps_panel, minsize=130, width=180)
        self.paned.add(self.chat_panel, minsize=300)
        self.root.after(150, self._set_initial_sash)

    def _set_initial_sash(self):
        try:
            self.paned.sash_place(0, 180, 0)
        except tk.TclError:
            pass

    # ----- UI state helpers -----
    def _keep_input_rtl(self, event=None):
        self.input_text.tag_add("rtl", "1.0", "end")

    def _on_input_key(self, event=None):
        if event is not None and hasattr(event, "keysym"):
            ks = (event.keysym or "").lower()
            kc = getattr(event, "keycode", 0)
            st = getattr(event, "state", 0)
            ctrl = bool(st & 0x4)
            shift = bool(st & 0x1)
            if (ctrl and (ks == "v" or kc == 86)) or (
                (ctrl or shift) and (ks == "insert" or kc == 45)
            ):
                return self._on_paste(event)
            if ctrl and (ks == "a" or kc == 65):
                return self._select_all_input(event)
            if ctrl and (ks == "c" or kc == 67):
                self.input_text.event_generate("<<Copy>>")
                return "break"
            if ctrl and (ks == "x" or kc == 88):
                self.input_text.event_generate("<<Cut>>")
                return "break"
        self._keep_input_rtl()
        self.root.after_idle(self._keep_input_rtl)

    def _select_all_input(self, event=None):
        self.input_text.tag_add("sel", "1.0", "end-1c")
        self.input_text.mark_set("insert", "end-1c")
        return "break"

    def _show_input_menu(self, event):
        try:
            self.input_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.input_menu.grab_release()
        return "break"

    def _on_paste(self, event=None):
        if str(self.input_text.cget("state")) != "normal":
            return "break"
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            return "break"
        if not text:
            return "break"
        now = time.monotonic()
        last_time, last_text = self._last_paste
        if text == last_text and now - last_time < 0.2:
            return "break"
        self._last_paste = (now, text)
        if self.input_text.tag_ranges("sel"):
            self.input_text.delete("sel.first", "sel.last")
        self.input_text.insert("insert", text)
        self._keep_input_rtl()
        self.root.after_idle(self._keep_input_rtl)
        return "break"

    def _online_config_complete(self):
        return bool(enabled_online_providers(self.online_config))

    def _on_toggle_online(self):
        if self.online_var.get() and not self._online_config_complete():
            self.online_var.set(False)
            self.open_online_settings()
            return
        self.online_config["use_online"] = bool(self.online_var.get())
        if self._online_config_complete():
            save_online_config(self.online_config)
        if self.online_var.get():
            LAST_ONLINE_USED["name"] = ""
            LAST_ONLINE_USED["model"] = ""
        if not self.busy:
            self._set_status(
                "آماده - آنلاین" if self.online_var.get() else "آماده", "#006400"
            )
        self._sync_source_ui()

    def _on_toggle_file_access(self):
        if self.file_access_var.get():
            self.append_chat("فایل", "دسترسی به فایل‌ها فعال شد.")
        else:
            self.append_chat("فایل", "دسترسی به فایل‌ها غیرفعال شد.")

    def _on_toggle_web_access(self):
        if self.web_access_var.get():
            self.append_chat("وب", "دسترسی به وب فعال شد.")
        else:
            self.append_chat("وب", "دسترسی به وب غیرفعال شد.")

    def _on_model_selected(self, event=None):
        value = self.model_var.get().strip()
        if not value or value not in list(self.model_combo["values"]):
            return
        was_online = self.online_var.get()
        self._local_model = value
        self.online_config["local_model"] = value
        if was_online:
            self.online_config["use_online"] = False
            self.online_var.set(False)
        save_online_config(self.online_config, quiet=True)
        if was_online and not self.busy:
            self._set_status("آماده", "#006400")
        self._sync_source_ui()

    def _online_active_text(self):
        providers = enabled_online_providers(self.online_config)
        if not providers:
            return "آنلاین: بدون سرویس فعال"
        if LAST_ONLINE_USED.get("model"):
            name = LAST_ONLINE_USED.get("name") or "API"
            return "آنلاین: %s / %s" % (name, LAST_ONLINE_USED["model"])
        p = providers[0]
        name = (p.get("name") or p.get("model") or "API").strip()
        return "آنلاین: %s / %s" % (name, (p.get("model") or "").strip())

    def _refresh_active_model(self):
        """Show in the top bar which model (local or online) is active."""
        if not hasattr(self, "active_model_label"):
            return
        if self.online_var.get():
            text = self._online_active_text()
            self.model_var.set(text)
        elif self._local_model:
            text = self._local_model
            self.model_var.set(text)
        else:
            text = "بدون مدل محلی"
            self.model_var.set("")
        self.active_model_label.configure(text="مدل اکتیو: " + text)

    def _sync_source_ui(self):
        if self.busy or not self.model_combo["values"]:
            self.model_combo.configure(state="disabled")
        else:
            self.model_combo.configure(state="readonly")
        self._refresh_active_model()

    def _on_enter(self, event):
        if event.state & 0x0001:  # Shift+Enter: new line
            return None
        self.send_chat()
        return "break"

    def _set_status(self, text, color):
        palette = {"#006400": "#16a34a", "#cc7a00": "#d97706", "#cc0000": "#dc2626"}
        self.status_label.configure(text=text, fg=palette.get(color, color))

    # ----- chat cards -----
    def _bind_chat_wheel(self, widget):
        widget.bind("<MouseWheel>", self._chat_wheel)
        widget.bind("<Button-4>", self._chat_wheel)
        widget.bind("<Button-5>", self._chat_wheel)

    def _chat_wheel(self, event):
        if getattr(event, "num", None) == 4:
            step = -3
        elif getattr(event, "num", None) == 5:
            step = 3
        else:
            step = -1 if event.delta > 0 else 1
        self.chat_canvas.yview_scroll(step, "units")
        return "break"

    def _on_chat_canvas_configure(self, event):
        self._chat_width = event.width
        self.chat_canvas.itemconfigure(self._chat_window, width=event.width)
        self._set_chat_wrap()

    def _on_chat_inner_configure(self, event):
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))

    def _set_chat_wrap(self):
        width = self._chat_width
        for label, kind in self._chat_wrap_labels:
            if kind == "user":
                wrap = max(140, int(width * 0.68))
            elif kind == "tool":
                wrap = max(160, int(width * 0.82))
            else:
                wrap = max(160, width - 40)
            try:
                label.configure(wraplength=wrap)
            except tk.TclError:
                pass

    def _chat_menu(self, text):
        menu = tk.Menu(self.root, tearoff=0)
        menu.add_command(
            label="کپی پیام",
            command=lambda: (
                self.root.clipboard_clear(),
                self.root.clipboard_append(text),
            ),
        )
        return menu

    def _show_chat_menu(self, menu, event):
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def append_chat(self, role, text):
        # name, bubble bg, header color, body color, kind
        styles = {
            "شما": ("شما", "#eef2ff", "#4f46e5", "#1e1b4b", "user"),
            "مدل": ("دستیار", "#ffffff", "#059669", "#111827", "model"),
            "فایل": ("فایل", "#f8fafc", "#475569", "#475569", "tool"),
            "وب": ("وب", "#f8fafc", "#b45309", "#475569", "tool"),
        }
        name, bg, head_fg, body_fg, kind = styles.get(role, styles["مدل"])
        outer = tk.Frame(self._chat_inner, bg="#ffffff")
        if kind == "user":
            outer.pack(anchor="e", padx=(40, 8), pady=(6, 2))
        else:
            outer.pack(fill="x", padx=(8, 12), pady=(6, 2))
        card = tk.Frame(outer, bg=bg, padx=12, pady=8)
        if kind == "user":
            card.pack(side="right")
        else:
            card.pack(side="left", fill="x", expand=True)

        head = tk.Label(
            card,
            text=("● " if kind != "tool" else "") + name,
            bg=bg,
            fg=head_fg,
            font=("Tahoma", 8, "bold"),
            anchor="e",
        )
        head.pack(fill="x")
        body = tk.Label(
            card,
            text=text,
            bg=bg,
            fg=body_fg,
            font=("Tahoma", 11 if kind != "tool" else 9),
            justify="right",
            anchor="e",
        )
        body.pack(fill="x", pady=(2, 0))
        self._chat_wrap_labels.append((body, kind))
        handle = {
            "body": body,
            "text": text,
            "widgets": (outer, card, head, body),
            "menu": self._chat_menu(text),
        }
        for widget in handle["widgets"]:
            self._bind_chat_wheel(widget)
            widget.bind(
                "<Button-3>", lambda e, h=handle: self._show_chat_menu(h["menu"], e)
            )
        self._set_chat_wrap()
        self.chat_canvas.update_idletasks()
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        self.chat_canvas.yview_moveto(1.0)
        return handle

    def update_stream_chat(self, handle, text):
        """Replace the text of a streaming chat bubble."""
        handle["text"] = text
        handle["body"].configure(text=text)
        self.chat_canvas.update_idletasks()
        self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all"))
        self.chat_canvas.yview_moveto(1.0)

    def finish_stream_chat(self, handle, text):
        """Set the final text of a streaming chat bubble and refresh its menu."""
        handle["menu"] = self._chat_menu(text)
        self.update_stream_chat(handle, text)

    def _stream_writer(self, role="مدل"):
        """Return (on_piece, close) callbacks that draw one streaming bubble."""
        state = {"handle": None, "raw": "", "pending": False, "closed": False}

        def visible():
            return stream_visible_text(state["raw"])

        def push():
            state["pending"] = False
            text = visible()
            if state["handle"] is None:
                state["handle"] = self.append_chat(role, text)
            else:
                self.update_stream_chat(state["handle"], text)

        def on_piece(piece):
            if not piece or state["closed"]:
                return
            state["raw"] += piece
            if not state["pending"]:
                state["pending"] = True
                try:
                    self.root.after(0, push)
                except Exception:
                    state["pending"] = False

        def close(final=None, empty=None):
            if state["closed"]:
                return state["handle"]
            state["closed"] = True
            text = visible() if final is None else final
            if not text:
                if not empty:
                    return None
                text = empty
            done = threading.Event()

            def flush():
                try:
                    if state["handle"] is None:
                        state["handle"] = self.append_chat(role, text)
                    else:
                        self.finish_stream_chat(state["handle"], text)
                finally:
                    done.set()

            try:
                self.root.after(0, flush)
                done.wait(5)
            except Exception:
                pass
            return state["handle"]

        return on_piece, close

    def append_step(self, text, status):
        prefix, _ = STEP_STYLES.get(status, ("     ", "#000000"))
        self.steps_text.configure(state="normal")
        self.steps_text.insert("end", prefix + text + "\n", status)
        self.steps_text.configure(state="disabled")
        self.steps_text.see("end")

    def clear_steps(self):
        self.steps_text.configure(state="normal")
        self.steps_text.delete("1.0", "end")
        self.steps_text.configure(state="disabled")

    def show_plan_steps(self, steps):
        self.clear_steps()
        for step in steps:
            self.append_step(step, "pending")

    def _load_models(self):
        """Ask Ollama for models in a background thread so the UI stays responsive."""
        self.model_combo.configure(state="disabled")
        threading.Thread(target=self._load_models_worker, daemon=True).start()

    def _load_models_worker(self):
        try:
            models = get_installed_models()
        except Exception:
            models = []
        try:
            self.root.after(0, lambda: self._apply_models(models))
        except Exception:
            pass

    def _apply_models(self, models):
        self.model_combo["values"] = models
        chosen = resolve_model_name(self.online_config.get("local_model"), models)
        if chosen:
            self._local_model = chosen
            self.model_var.set(chosen)
        elif not self.online_var.get():
            self._set_status("آماده - مدل محلی در دسترس نیست", "#cc7a00")
        self._sync_source_ui()

    def open_skills_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("مهارت‌ها")
        dlg.configure(bg="#f0f0f0")
        dlg.resizable(False, False)
        dlg.transient(self.root)

        body = tk.Frame(dlg, bg="#f0f0f0", padx=14, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(
            body,
            text="مهارت‌های فعال (فایل‌های متنی در پوشهٔ skills)",
            bg="#f0f0f0",
            font=("Tahoma", 10, "bold"),
            anchor="e",
        ).pack(fill="x", pady=(0, 6))

        skills = read_skills()
        if not skills:
            tk.Label(
                body,
                text="هیچ مهارتی در پوشهٔ skills نیست.\nیک فایل متنی (.md یا .txt) در آن پوشه بگذارید.",
                bg="#f0f0f0",
                fg="#555555",
                font=("Tahoma", 9),
                anchor="e",
                justify="right",
            ).pack(fill="x", pady=(0, 8))
        else:
            enabled = load_enabled_skills()

            def on_toggle(name, var):
                if var.get():
                    enabled.add(name)
                else:
                    enabled.discard(name)
                save_enabled_skills(enabled)

            for name in skills:
                var = tk.BooleanVar(value=name in enabled)
                tk.Checkbutton(
                    body,
                    text=name,
                    variable=var,
                    bg="#f0f0f0",
                    activebackground="#f0f0f0",
                    font=("Tahoma", 9),
                    anchor="e",
                    justify="right",
                    command=lambda n=name, v=var: on_toggle(n, v),
                ).pack(anchor="e", pady=2)

        tk.Button(
            body, text="بستن", font=("Tahoma", 10), command=dlg.destroy
        ).pack(anchor="e", pady=(10, 0), ipadx=8)

        dlg.update_idletasks()
        x = self.root.winfo_rootx() + max(10, (self.root.winfo_width() - dlg.winfo_width()) // 2)
        y = self.root.winfo_rooty() + 30
        dlg.geometry("+%d+%d" % (x, y))
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.grab_set()

    def open_online_settings(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("تنظیمات هوش مصنوعی آنلاین")
        dlg.configure(bg="#f0f0f0")
        dlg.resizable(False, False)
        dlg.transient(self.root)

        providers = [dict(p) for p in (self.online_config.get("providers") or [])]
        if not providers:
            providers = [{
                "name": "سرویس جدید",
                "base_url": "",
                "api_key": "",
                "model": "",
                "enabled": True,
            }]
        state = {"idx": 0, "loading": False, "job": None}

        name_var = tk.StringVar()
        url_var = tk.StringVar()
        key_var = tk.StringVar()
        model_var = tk.StringVar()
        enabled_var = tk.BooleanVar(value=True)
        show_var = tk.BooleanVar(value=False)
        pick_var = tk.StringVar()

        body = tk.Frame(dlg, bg="#f0f0f0", padx=14, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(
            body,
            text="سرویس سازگار با OpenAI (چند سرویس؛ اگر اولی جواب ندهد، بعدی امتحان می‌شود)",
            bg="#f0f0f0",
            font=("Tahoma", 10, "bold"),
            anchor="e",
        ).pack(fill="x", pady=(0, 8))

        pick_row = tk.Frame(body, bg="#f0f0f0")
        pick_row.pack(fill="x", pady=(0, 4))
        tk.Label(
            pick_row, text="سرویس:", bg="#f0f0f0", font=("Tahoma", 10)
        ).pack(side="right", padx=(4, 0))
        pick_combo = ttk.Combobox(
            pick_row,
            textvariable=pick_var,
            state="readonly",
            width=34,
            font=("Tahoma", 9),
        )
        pick_combo.pack(side="right", padx=4)

        def provider_label(p, i):
            name = (p.get("name") or p.get("model") or "سرویس").strip()
            model = (p.get("model") or "").strip()
            state_txt = "" if p.get("enabled", True) else " [غیرفعال]"
            label = "%d. %s" % (i + 1, name)
            if model and model != name:
                label += " - " + model
            return label + state_txt

        def refresh_combo():
            values = [provider_label(p, i) for i, p in enumerate(providers)]
            pick_combo["values"] = values
            if 0 <= state["idx"] < len(values):
                pick_var.set(values[state["idx"]])
            else:
                pick_var.set("")

        def add_row(label, var, show=None):
            tk.Label(
                body,
                text=label,
                bg="#f0f0f0",
                font=("Tahoma", 10),
                anchor="e",
            ).pack(fill="x", pady=(6, 2))
            kwargs = {
                "textvariable": var,
                "font": ("Tahoma", 10),
                "justify": "left",
                "width": 48,
            }
            if show:
                kwargs["show"] = show
            entry = tk.Entry(body, **kwargs)
            entry.pack(fill="x")
            return entry

        def autosave():
            state["job"] = None
            if state["loading"] or not providers:
                return
            idx = state["idx"]
            if not (0 <= idx < len(providers)):
                return
            url = url_var.get().strip()
            key = key_var.get().strip()
            model = model_var.get().strip()
            name = name_var.get().strip() or model or "سرویس"
            providers[idx] = {
                "name": name,
                "base_url": url,
                "api_key": key,
                "model": model,
                "enabled": bool(enabled_var.get()),
            }
            cfg = {
                "use_online": bool(self.online_config.get("use_online")),
                "providers": [dict(p) for p in providers],
            }
            if save_online_config(cfg, quiet=True):
                self.online_config = cfg
            refresh_combo()

        def flush_save():
            if state["job"]:
                try:
                    dlg.after_cancel(state["job"])
                except Exception:
                    pass
                state["job"] = None
            autosave()

        def schedule_save(*_):
            if state["loading"]:
                return
            if state["job"]:
                try:
                    dlg.after_cancel(state["job"])
                except Exception:
                    pass
            state["job"] = dlg.after(300, autosave)

        def load_provider(idx, initial=False):
            if not initial:
                flush_save()
            state["idx"] = idx
            state["loading"] = True
            p = providers[idx] if 0 <= idx < len(providers) else {}
            name_var.set(p.get("name") or "")
            url_var.set(p.get("base_url") or "")
            key_var.set(p.get("api_key") or "")
            model_var.set(p.get("model") or "")
            enabled_var.set(bool(p.get("enabled", True)))
            state["loading"] = False
            refresh_combo()

        def on_pick(event=None):
            value = pick_var.get()
            for i, p in enumerate(providers):
                if provider_label(p, i) == value:
                    load_provider(i)
                    break

        def add_provider():
            flush_save()
            providers.append({
                "name": "سرویس جدید",
                "base_url": "",
                "api_key": "",
                "model": "",
                "enabled": True,
            })
            load_provider(len(providers) - 1, initial=True)
            url_entry.focus_set()

        def delete_provider():
            if not providers:
                return
            idx = state["idx"]
            name = providers[idx].get("name") or "این سرویس"
            if not messagebox.askyesno(
                "حذف سرویس",
                "سرویس «%s» حذف شود؟" % name,
                parent=dlg,
            ):
                return
            flush_save()
            providers.pop(idx)
            if not providers:
                providers.append({
                    "name": "سرویس جدید",
                    "base_url": "",
                    "api_key": "",
                    "model": "",
                    "enabled": True,
                })
            load_provider(min(idx, len(providers) - 1), initial=True)
            flush_save()

        pick_combo.bind("<<ComboboxSelected>>", on_pick)
        tk.Button(
            pick_row, text="افزودن", font=("Tahoma", 8), command=add_provider
        ).pack(side="left", padx=(2, 0))
        tk.Button(
            pick_row, text="حذف", font=("Tahoma", 8), command=delete_provider
        ).pack(side="left", padx=(2, 0))

        presets = tk.Frame(body, bg="#f0f0f0")
        presets.pack(fill="x", pady=(0, 2))

        def apply_preset(url, model):
            url_var.set(url)
            model_var.set(model)

        tk.Button(
            presets,
            text="هوشیار ۲۴",
            font=("Tahoma", 8),
            command=lambda: apply_preset(
                "https://houshyar24.ir/api/openai/v1", "code/gpt-6-luna"
            ),
        ).pack(side="right", padx=(4, 0))
        tk.Button(
            presets,
            text="هوشیار (hoshcode رایگان)",
            font=("Tahoma", 8),
            command=lambda: apply_preset(
                "https://api.houshiar-ai.ir/v1", "hoshcode"
            ),
        ).pack(side="right", padx=(4, 0))

        add_row("نام سرویس:", name_var)
        url_entry = add_row("آدرس سایت / API (مثلاً https://api.openai.com/v1):", url_var)
        key_entry = add_row("کلید API (در صورت نیاز):", key_var, show="*")
        tk.Checkbutton(
            body,
            text="نمایش کلید",
            variable=show_var,
            bg="#f0f0f0",
            activebackground="#f0f0f0",
            font=("Tahoma", 9),
            command=lambda: key_entry.configure(show="" if show_var.get() else "*"),
        ).pack(anchor="e", pady=(2, 0))
        add_row("نام مدل (مثلاً gpt-4o-mini):", model_var)
        tk.Checkbutton(
            body,
            text="این سرویس فعال باشد (در لیست امتحان شود)",
            variable=enabled_var,
            bg="#f0f0f0",
            activebackground="#f0f0f0",
            font=("Tahoma", 9),
        ).pack(anchor="e", pady=(4, 0))

        hint = (
            "آدرس پایه کافی است؛ خود برنامه /chat/completions را اضافه می‌کند.\n"
            "سرویس‌های بدون کلید: Free.ai، Kilo Gateway، BlockRun، OVHcloud.\n"
            "اگر سرویسی خطا بدهد یا جواب خالی بدهد، برنامه خودکار سرویس بعدی را امتحان می‌کند.\n"
            "همه تغییرها خودکار در online_config.json ذخیره می‌شوند."
        )
        tk.Label(
            body,
            text=hint,
            bg="#f0f0f0",
            fg="#555555",
            font=("Tahoma", 9),
            anchor="e",
            justify="right",
            wraplength=500,
        ).pack(fill="x", pady=(6, 8))

        btns = tk.Frame(body, bg="#f0f0f0")
        btns.pack(fill="x")

        def do_save(event=None):
            flush_save()
            idx = state["idx"]
            if not (0 <= idx < len(providers)):
                return
            p = providers[idx]
            if not p.get("base_url") or not p.get("model"):
                messagebox.showwarning(
                    "هشدار", "آدرس API و نام مدل را وارد کنید.", parent=dlg
                )
                return
            if not p.get("enabled", True):
                messagebox.showwarning(
                    "هشدار",
                    "این سرویس غیرفعال است؛ اول تیک «این سرویس فعال باشد» را بزنید.",
                    parent=dlg,
                )
                return
            endpoint = online_endpoint(p["base_url"])
            if not re.match(r"^https?://[^\s/]+", endpoint, re.I):
                messagebox.showwarning(
                    "هشدار",
                    "آدرس API معتبر نیست.\nنمونه: https://api.openai.com/v1",
                    parent=dlg,
                )
                return
            cfg = {
                "use_online": True,
                "providers": [dict(item) for item in providers],
            }
            if save_online_config(cfg):
                self.online_config = cfg
                self.online_var.set(True)
                LAST_ONLINE_USED["name"] = ""
                LAST_ONLINE_USED["model"] = ""
                self._sync_source_ui()
                if not self.busy:
                    self._set_status("آماده - آنلاین", "#006400")
                dlg.destroy()

        tk.Button(
            btns, text="ذخیره و فعال‌سازی", font=("Tahoma", 10, "bold"), command=do_save
        ).pack(side="left", ipadx=6)
        tk.Button(
            btns, text="بستن", font=("Tahoma", 10), command=lambda: on_close_dialog()
        ).pack(side="left", padx=(6, 0), ipadx=6)

        def on_close_dialog():
            flush_save()
            self._refresh_active_model()
            dlg.destroy()

        refresh_combo()
        load_provider(0, initial=True)
        for _var in (name_var, url_var, key_var, model_var):
            _var.trace_add("write", schedule_save)
        enabled_var.trace_add("write", schedule_save)

        dlg.protocol("WM_DELETE_WINDOW", on_close_dialog)
        dlg.bind("<Escape>", lambda e: on_close_dialog())
        dlg.bind("<Return>", do_save)

        dlg.update_idletasks()
        x = self.root.winfo_rootx() + max(10, (self.root.winfo_width() - dlg.winfo_width()) // 2)
        y = self.root.winfo_rooty() + 30
        dlg.geometry("+%d+%d" % (x, y))
        dlg.grab_set()
        url_entry.focus_set()

    # ----- actions -----
    def send_chat(self):
        if self.busy:
            return
        msg = self.input_text.get("1.0", "end-1c").strip()
        if not msg:
            return
        model = (self._local_model or self.model_var.get()).strip()
        # No local model? Use online automatically if a provider is set up.
        want_online = self.online_var.get() or (
            not model and self._online_config_complete()
        )
        if want_online:
            if not self._online_config_complete():
                messagebox.showwarning(
                    "هشدار",
                    "ابتدا در «تنظیمات API» دست‌کم یک سرویس فعال با آدرس و نام مدل وارد کنید.",
                    parent=self.root,
                )
                return
            online = {
                "use_online": True,
                "providers": [dict(p) for p in self.online_config.get("providers", [])],
            }
            model = ""
            LAST_ONLINE_USED["name"] = ""
            LAST_ONLINE_USED["model"] = ""
            self._refresh_active_model()
        else:
            online = None
            if not model:
                messagebox.showwarning(
                    "هشدار",
                    "هیچ مدلی در دسترس نیست. Ollama را روشن کنید یا AI آنلاین را در «تنظیمات API» فعال کنید.",
                    parent=self.root,
                )
                return

        history = history_for_model(self.history)
        self._add_history("user", msg)

        self.append_chat("شما", msg)
        self.input_text.delete("1.0", "end")

        self.busy = True
        self.cancel_event = threading.Event()
        self.input_text.configure(state="disabled")
        self.btn_send.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.model_combo.configure(state="disabled")
        self.online_check.configure(state="disabled")
        self.online_btn.configure(state="disabled")
        self.skills_btn.configure(state="disabled")
        self.restore_btn.configure(state="disabled")
        self.new_chat_btn.configure(state="disabled")
        self.file_access_check.configure(state="disabled")
        self.web_access_check.configure(state="disabled")
        self._set_status("در حال تحلیل درخواست...", "#cc7a00")
        self.root.configure(cursor="watch")

        worker = threading.Thread(
            target=self._run_task,
            args=(
                msg, model, online, self.cancel_event, history,
                bool(self.file_access_var.get()), bool(self.web_access_var.get()),
            ),
            daemon=True,
        )
        worker.start()

    def _add_history(self, role, content):
        text = (content or "").strip()
        if role not in ("user", "assistant") or not text:
            return
        self.history.append({"role": role, "content": text})
        self.history = self.history[-MAX_HISTORY_STORED:]
        save_history(self.history)

    def stop(self):
        if self.busy:
            self.cancel_event.set()
            close_active_responses()
            self._set_status("در حال توقف...", "#cc0000")

    def on_restore_last_change(self):
        ok, message = restore_last_change(BASE_DIR)
        if ok:
            self.append_step(message, "done")
            self.append_chat("سیستم", message)
            messagebox.showinfo("بازگرداندن آخرین تغییر", message, parent=self.root)
        else:
            messagebox.showwarning("بازگرداندن آخرین تغییر", message, parent=self.root)
        return "break"

    def _run_task(self, msg, model, online, cancel, history, use_file=False, use_web=False):
        if needs_analysis(msg):
            self._run_steps(msg, model, online, cancel, history, use_file, use_web)
        else:
            self._run_direct(msg, model, online, cancel, history, use_file, use_web)
        try:
            self.root.after(0, self._finish_task)
        except Exception:
            pass

    def _ask_approval(self, tool, path, call, cancel):
        """Ask the user on the main thread before a file write or edit."""
        if cancel.is_set():
            return False
        label = TOOL_LABELS.get(tool) or tool
        detail = approval_detail(tool, path, call)
        answer = {"ok": False}
        done = threading.Event()

        def ask():
            try:
                answer["ok"] = bool(messagebox.askyesno(
                    "تأیید تغییر فایل",
                    "اجازه می‌دهی این کار انجام شود؟\n\n%s\nمسیر: %s\n%s" % (label, path, detail),
                    parent=self.root,
                ))
            except Exception:
                answer["ok"] = False
            finally:
                done.set()

        try:
            self.root.after(0, ask)
        except Exception:
            return False
        while not done.wait(0.1):
            if cancel.is_set():
                return False
        return answer["ok"]

    def _handle_tool(self, call, cancel):
        tool = str(call.get("tool") or "").strip()
        label = TOOL_LABELS.get(tool) or WEB_LABELS.get(tool) or tool
        target = str(call.get("path") or call.get("url") or call.get("query") or "").strip()
        if tool in WEB_LABELS:
            chat_role = "وب"
        else:
            chat_role = "فایل"
            call_path = resolve_tool_path(str(call.get("path") or ""), BASE_DIR)
            target = call_path or target
        self.root.after(
            0, lambda: self.append_step("در حال اجرا: %s -> %s" % (label, target), "running")
        )
        if tool in WEB_LABELS:
            ok, result = execute_web_tool(call, cancel)
        else:
            err = tool_path_error(call_path, BASE_DIR)
            if err:
                ok, result = False, err
            elif tool in WRITE_TOOLS and not self._ask_approval(tool, target, call, cancel):
                ok = False
                if cancel.is_set():
                    result = "[خطا: فایل تغییر نکرد؛ عملیات متوقف شد.]"
                else:
                    result = "[خطا: فایل تغییر نکرد؛ کاربر اجازه نداد.]"
            else:
                ok, result = execute_file_tool(call, BASE_DIR)
        self.root.after(
            0,
            lambda: self.append_step(
                ("انجام شد: " if ok else "خطا: ") + label + " -> " + target,
                "done" if ok else "error",
            ),
        )
        short = result if len(result) <= 1500 else result[:1500] + "\n..."
        self.root.after(0, lambda: self.append_chat(chat_role, short))
        return result

    def _answer_with_tools(self, prompt, system, model, online, cancel, max_rounds=6, history=None, use_file=None, use_web=None, on_piece=None):
        """Ask the model and run any approved file/web tool calls in a loop."""
        if use_file is None:
            use_file = bool(self.file_access_var.get())
        if use_web is None:
            use_web = bool(self.web_access_var.get())
        use_tools = use_file or use_web
        native_tools = build_online_tool_specs(use_file, use_web) if online else []
        sys_text = self._system_with_skills(system)
        if native_tools:
            sys_text += "\n\n" + NATIVE_TOOL_SYSTEM
        else:
            if use_file:
                sys_text += "\n\n" + FILE_TOOL_SYSTEM
            if use_web:
                sys_text += "\n\n" + WEB_TOOL_SYSTEM
        def allowed(tool):
            return (tool in WEB_LABELS and use_web) or (
                tool in TOOL_LABELS and use_file
            )

        messages = build_messages(sys_text, prompt, history)
        answer = ""
        finished = False
        for round_no in range(max_rounds):
            if cancel.is_set():
                break
            api_calls = []
            answer = chat_messages(
                model, messages, cancel, max_tokens=1024, online=online, on_piece=on_piece,
                tools=native_tools or None,
                tool_calls_out=api_calls if native_tools else None,
            )
            if cancel.is_set():
                break
            if native_tools:
                if not api_calls:
                    finished = True
                    break
                if answer and on_piece:
                    # Keep the model's short note before its tool calls readable.
                    on_piece("\n\n")
                messages.append(
                    {
                        "role": "assistant",
                        "content": answer or "",
                        "tool_calls": [
                            {
                                "id": c["id"],
                                "type": "function",
                                "function": {
                                    "name": c["name"],
                                    "arguments": c["raw"] or "{}",
                                },
                            }
                            for c in api_calls
                        ],
                    }
                )
                for c in api_calls:
                    if cancel.is_set():
                        break
                    tool = str(c["name"] or "").strip()
                    if not allowed(tool):
                        result = "[خطا: این ابزار اجازه ندارد: %s]" % tool
                    elif not isinstance(c.get("arguments"), dict):
                        result = "[خطا: آرگومان‌های ابزار قابل خواندن نیست.]"
                    else:
                        call = dict(c["arguments"])
                        call["tool"] = tool
                        result = self._handle_tool(call, cancel)
                    messages.append(
                        {"role": "tool", "tool_call_id": c["id"], "content": result}
                    )
                if cancel.is_set():
                    break
                continue
            finished = True
            calls = parse_tool_calls(answer) if use_tools else []
            if not calls:
                break
            messages.append({"role": "assistant", "content": answer})
            results = []
            for call in calls:
                if cancel.is_set():
                    break
                tool = str(call.get("tool") or "").strip()
                if allowed(tool):
                    results.append(self._handle_tool(call, cancel))
                else:
                    results.append("[خطا: این ابزار اجازه ندارد: %s]" % tool)
            if cancel.is_set():
                break
            messages.append(
                {
                    "role": "user",
                    "content": "نتیجه ابزار:\n" + "\n---\n".join(results)
                    + "\n\nادامه بده یا جواب نهایی را بنویس.",
                }
            )
        if native_tools:
            if not finished and not cancel.is_set():
                return "[خطا: مدل بعد از %d دور پاسخ نهایی نداد.]" % max_rounds
            return answer
        return strip_tool_blocks(answer) if use_tools else answer

    def _system_with_skills(self, system):
        """Add the text of enabled skills to the system prompt."""
        skills_text = active_skills_text()
        if not skills_text:
            return system
        return (system + "\n\n" + skills_text) if system else skills_text

    def _run_direct(self, msg, model, online, cancel, history=None, use_file=False, use_web=False):
        self.root.after(0, lambda: self._set_status("در حال پاسخ مستقیم...", "#cc7a00"))
        self.root.after(0, self.clear_steps)
        self.root.after(
            0,
            lambda: self.append_step(
                "سوال ساده است؛ بدون تحلیل و در یک درخواست جواب داده می‌شود.", "running"
            ),
        )

        on_piece, close = self._stream_writer("مدل")
        answer = self._answer_with_tools(
            msg, DIRECT_SYSTEM, model, online, cancel, history=history,
            use_file=use_file, use_web=use_web, on_piece=on_piece,
        )

        if cancel.is_set():
            close(empty="[متوقف شد]")
            self.root.after(0, lambda: self.append_step("متوقف شد", "error"))
            return

        if answer and not answer.startswith("[خطا"):
            self._add_history("assistant", answer)
        close(final=answer or "[پاسخ خالی]")
        self.root.after(0, lambda: self.append_step("انجام شد: پاسخ مستقیم", "done"))
        self.root.after(0, lambda: self._set_status("انجام شد", "#006400"))

    def _run_steps(self, msg, model, online, cancel, history=None, use_file=False, use_web=False):
        self.root.after(0, lambda: self._set_status("در حال تحلیل و برنامه‌ریزی...", "#cc7a00"))
        self.root.after(0, self.clear_steps)
        self.root.after(
            0, lambda: self.append_step("در حال تحلیل سوال و ساختن مراحل...", "running")
        )

        plan_prompt = (
            "کار زیر را به مراحل کوچک و قابل اجرا تقسیم کن. "
            "هر مرحله را در یک خط جداگانه با شماره بنویس (مثلاً 1. اولین مرحله). "
            "اگر کار ساده است، فقط یک مرحله بنویس.\n\nکار: " + msg
        )
        plan_messages = build_messages(
            self._system_with_skills(PLAN_SYSTEM), plan_prompt, history
        )
        plan_piece, plan_close = self._stream_writer("مدل")
        plan = chat_messages(
            model, plan_messages, cancel, online=online, on_piece=plan_piece
        )

        if cancel.is_set():
            plan_close()
            self.root.after(0, lambda: self.append_chat("مدل", "[متوقف شد]"))
            self.root.after(0, lambda: self.append_step("متوقف شد", "error"))
            return

        steps = parse_steps(plan) or [msg]
        plan_close(final="برنامه: " + plan)
        self.root.after(0, lambda: self.show_plan_steps(steps))

        results = []
        saved = []
        total = len(steps)
        for i, step in enumerate(steps, start=1):
            if cancel.is_set():
                break
            self.root.after(
                0,
                lambda i=i, total=total: self._set_status(
                    "در حال اجرای مرحله %d از %d..." % (i, total), "#cc7a00"
                ),
            )
            self.root.after(
                0, lambda step=step: self.append_step(">>> در حال اجرا: " + step, "running")
            )

            exec_prompt = (
                "مرحله %d از %d: %s\n\nکار اصلی: %s\n\nنتایج مراحل قبلی:\n%s\n\n"
                "این مرحله را انجام بده و نتیجه را بنویس."
                % (i, total, step, msg, "\n".join(results))
            )
            step_piece, step_close = self._stream_writer("مدل")
            result = self._answer_with_tools(
                exec_prompt, STEP_SYSTEM, model, online, cancel, history=history,
                use_file=use_file, use_web=use_web, on_piece=step_piece,
            )

            if cancel.is_set():
                step_close()
                break

            entry = "مرحله %d: %s" % (i, result)
            results.append(entry)
            if result and not result.startswith("[خطا"):
                saved.append(entry)
            self.root.after(
                0, lambda step=step: self.append_step("انجام شد: " + step, "done")
            )
            step_close(final=entry)

        if saved:
            self._add_history("assistant", "\n".join(saved))

        if cancel.is_set():
            self.root.after(
                0, lambda: self.append_chat("مدل", "[متوقف شد توسط کاربر]")
            )
            self.root.after(0, lambda: self.append_step("متوقف شد", "error"))
        else:
            self.root.after(0, lambda: self._set_status("انجام شد", "#006400"))

    def _finish_task(self):
        self.busy = False
        self.input_text.configure(state="normal")
        self._keep_input_rtl()
        self.btn_send.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.online_check.configure(state="normal")
        self.online_btn.configure(state="normal")
        self.skills_btn.configure(state="normal")
        self.restore_btn.configure(state="normal")
        self.new_chat_btn.configure(state="normal")
        self.file_access_check.configure(state="normal")
        self.web_access_check.configure(state="normal")
        self._sync_source_ui()
        self.root.configure(cursor="")
        if self.status_label.cget("text").startswith("در حال"):
            self._set_status("آماده", "#006400")
        self.input_text.focus_set()

    def on_close(self):
        self.cancel_event.set()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = EditorApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()
