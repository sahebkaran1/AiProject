# Persian AI Chat — Ollama & Online LLMs

[![Tests](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml/badge.svg)](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml)

A Persian-language desktop chat app built with Python and Tkinter. It works with local Ollama models and with online OpenAI-compatible APIs. It supports streaming replies, native tool calling for online models, file tools with approval prompts and backups, web access, chat memory, and reusable skills. It runs on Windows and Linux, and its unit tests need no API key or internet access.

**English** | **فارسی:** [README.md](README.md)

## Features

- The active model is shown in the top bar.
- Options to allow file access and web access (page reading and search).
- Chat memory and reusable skills.
- Simple questions are answered directly; complex tasks are split into small steps.
- Streaming replies: the answer appears in the chat window as it arrives.
- Native tool calling for online models.

## Run on Windows

1. Install Python 3.12 from python.org and tick **Add python.exe to PATH**. Tkinter comes with it.
2. Install Ollama from ollama.com and keep it running.
3. Pull a model, for example:

   ```
   ollama pull qwen2.5:7b
   ```

4. Run the app: double-click `tools\editor.cmd`, or use a terminal:

   ```
   python tools/editor.py
   ```

   For an optional separate environment:

   ```
   python -m venv .venv
   .venv\Scripts\pip install certifi
   .venv\Scripts\python tools\editor.py
   ```

`certifi` is optional. It makes secure connections to online services more reliable.

## Run on Linux

1. Install the packages:

   ```
   sudo apt install python3 python3-tk python3-venv
   ```

2. Install Ollama:

   ```
   curl -fsSL https://ollama.com/install.sh | sh
   ```

3. Pull a model:

   ```
   ollama pull qwen2.5:7b
   ```

4. Run the app:

   ```
   python3 tools/editor.py
   ```

   Or use a separate environment:

   ```
   python3 -m venv .venv
   .venv/bin/pip install certifi
   .venv/bin/python tools/editor.py
   ```

## Ollama models

Ollama must be running at `http://127.0.0.1:11434`. The active model is shown in the top bar ("Active model"), and you can change it from the list next to the message box. If Ollama is not running or no model is installed, the app shows no error and uses online AI instead. If no model is selected, it prefers these models in order:

- `nanbeige/Nanbeige4.3-3B`
- `qwen2.5:7b`
- `qwen2.5:3b`
- `llama3.2:3b`

Examples of other models: `ollama pull qwen2.5:3b` or `ollama pull llama3.2:3b`.

## Online API settings

- Tick **Use online AI** and open **API settings** next to it.
- For each service, enter a name, base URL, API key (if needed), and model name. The app adds `/chat/completions` to the base URL itself.
- You can add several services. They are tried in list order; if one fails or returns an empty answer, the app automatically tries the next one.
- Services that need no API key: Free.ai, Kilo Gateway, BlockRun, OVHcloud.
- All settings are saved automatically in `tools/online_config.json`. This file is not in git; do not make API keys public.

## Native tool calling for online models

- In online mode, the app sends tools in the standard API format (`tools` list with each tool's name and arguments). The model decides which tool to call.
- Only allowed tools are sent: with **Allow file access** on, five file tools (`read_file`, `write_file`, `edit_file`, `list_dir`, `make_dir`); with **Allow web access** on, three web tools (`search_web`, `fetch_url`, `get_weather`).
- The app runs the tool call from the model and sends the result back with the `tool` role. This repeats up to 6 rounds until the model writes a final answer.
- All local-mode rules also apply here: access only inside the working folder, settings and history files are blocked, an approval prompt appears for writing and editing, and a backup is made before each change.
- Before applying a change, the approval prompt shows a summary: the first lines of content for a new file, removed (-) and added (+) lines for a replacement, and old and new text for an edit.
- If a tool is not allowed or an argument is invalid, the app sends an error message back to the model so it can try again.
- Local Ollama models call tools with `[[FILE_TOOL]]` and `[[WEB_TOOL]]` text blocks, as before.

## Streaming replies

- Replies from online and local models arrive in pieces and are shown in the chat bubble at once; you do not have to wait for the full answer.
- If a local model writes a `[[...]]` tool block, that block is hidden until it is complete.
- With the stop button, the text received so far stays in the window and the message "Stopped" appears. The "Empty reply" message appears only when no text has arrived yet.

## Retry on temporary network errors

- Services with an API key are tried first, then the free services. Each group keeps the list order.
- A free service with the same address and model as a service with a key is skipped.
- The request timeout for services with an API key is 45 seconds.
- Services without a key (free) use a shorter timeout (12 seconds) and do not retry temporary errors; the app moves to the next service at once, so the user waits less.
- All services together have at most 100 seconds for one request. When this time is over, the app stops trying other services.
- For services with a key, if a temporary error occurs (timeout, dropped connection, or server error 502, 503, 504) and no text has been shown to the user yet, the same service is tried once more.
- If part of the answer has already been shown, the request is not retried, so the text does not appear twice; the app moves to the next service.
- Permanent errors such as an invalid key (401) or rate limit (429) are not retried; the app immediately tries the next service in the list.

## Chat memory

- Each message and model reply is saved in `tools/chat_history.json`.
- In later turns, earlier messages are sent to the model so it remembers previous work.
- When you close and reopen the app, earlier messages appear in the chat window.
- At most the last 10 messages (about 6000 characters) are sent to the model. Up to the last 200 messages stay on disk, and error replies are not saved.
- The **New chat** button at the top of the chat window clears the chat on screen and the chat memory after your confirmation, then starts fresh. To clear manually, delete `tools/chat_history.json`.

## Skills

- Every `.md` or `.txt` file in `tools/skills/` is a skill. The file name is the skill name, and the file text is its instruction.
- The **Skills** button in the top bar opens a checklist. Each tick is saved immediately.
- The text of ticked skills is added to the model's system prompt in direct answers, task steps, and planning.
- Ticks are saved in `tools/skills_config.json`.
- The model uses `list_skills`, `write_skill`, and `set_skill_enabled` to search, create or edit, and enable or disable skills. Skill writes and changes need user approval.
- Example: `tools/skills/short-answer.md`.

## Tests

The tests use only the Python standard library and need no API key or internet access. Run them from the project root:

```
python -m unittest discover -s tests
```

- On Linux, run the same command with `python3`.
- 79 tests in three files: file guard and paths (`tests/test_editor_guard.py`), backup and restore (`tests/test_editor_backup.py`), and online tools, failover, streaming, and approval prompt text (`tests/test_online_tools.py`).
- The online tests use a local sample server and do not connect to the outside network.

## Saved files (not in git)

If you move the project to another machine, copy these files too:

- `tools/online_config.json` — services and API keys
- `tools/chat_history.json` — chat memory
- `tools/skills_config.json` — active skills

## Project structure

- `tools/editor.py` — main app (Tkinter)
- `tools/editor.cmd` — Windows launcher
- `tools/skills/` — skill files
- `tests/` — unit tests
- `.github/workflows/tests.yml` — runs the tests automatically on GitHub
- `crew/ollama_crew.py` — separate sample with CrewAI and Ollama
- `requirements.txt` — Python dependencies (`certifi` for secure connections; `crewai` optional, only for the crew sample)
- `LICENSE` — MIT License
- `README.en.md` — English README (this file)

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
