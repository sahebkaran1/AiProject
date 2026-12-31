# Persian AI Chat — Ollama & Online LLMs

[![Tests](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml/badge.svg)](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml)

A Persian-language desktop chat app built with Python and Tkinter. It works with local Ollama models and with online OpenAI-compatible APIs. It supports streaming replies, native tool calling for online models, file tools with approval prompts and backups, web access, chat memory, and reusable skills. It runs on Windows and Linux, and its unit tests need no API key or internet access.

**English** | **فارسی:** [README.md](README.md)

## Features

- The active model is shown in the top bar.
- Two top-bar toggles: "اینترنت" (online AI and web tools together) and "فایل" (files and commands).
- Chat memory and reusable skills.
- Simple questions are answered directly; complex tasks are split into small steps.
- Streaming replies: the answer appears in the chat window as it arrives.
- Native tool calling for online models.
- Numbered command queue: type the next commands while the AI is answering, edit or delete pending ones, and they run one after another.
- Queue jumps and loops: "برو به فرمان ۴" (go to command 4), "از مرحله ۲ دوباره اجرا کن" (rerun from step 2), or "۳ بار پرش کن به ۴" (jump to command 4 three times).
- Text edit/delete commands: "فرمان ۲ را حذف کن" or "دستور ۳ را ویرایش کن به: متن جدید".
- Human-like replies: when internet is off and you ask for a web search, the app plainly replies "دسترسی اینترنت ندارم" (I have no internet access); "ادامه بده" resumes a paused queue or continues the last option/step of the previous answer.
- Repeated error messages are shown only once.
- Self-code editing: the `tools` folder (including `tools/editor.py`) is writable from any working folder so the assistant can improve itself. Editing the app's own source and creating, editing, or toggling skills always show a separate approval dialog with a preview, even when file access is on.
- Standing permissions: with the top-bar access toggles on, ordinary tasks run without asking again; the current-activity strip shows exactly what is executing.
- Clarifying questions: the assistant can call the `ask_user` tool to ask you a question in a dialog and continue after you answer.
- Image analysis: use the "ارسال عکس" button to attach an image file, or paste an image from the clipboard with Ctrl+V (or Ctrl+Shift+V / right-click → "چسباندن عکس از کلیپ‌بورد"). A preview appears above the input before sending; images are sent to vision-capable online models as `image_url` content parts and to local Ollama models in the `images` array.
- Clickable suggestions: the "پیشنهادهای بعدی:" suggestions under each answer are shown as buttons; clicking one sends that suggestion as the next user request (or queues it while a task is running).
- Correct Persian/RTL display: the input box, chat bubbles, steps, queue rows, and labels keep Persian word order (paths, URLs, parentheses, and percentages) right-to-left while English/code lines stay left-to-right. Invisible display marks are stripped from sent, stored, and copied text.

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

- Tick **اینترنت** in the top bar and open **تنظیمات AI آنلاین** (online AI settings) from the **منو** menu. That single toggle enables both online AI and web tools.
- For each service, enter a name, base URL, API key (if needed), and model name. The app adds `/chat/completions` to the base URL itself.
- You can add several services. They are tried in list order; if one fails or returns an empty answer, the app automatically tries the next one.
- Services that need no API key: Free.ai, Kilo Gateway, BlockRun, OVHcloud.
- All settings are saved automatically in `tools/online_config.json`. This file is not in git; do not make API keys public.

## Native tool calling for online models

- In online mode, the app sends tools in the standard API format (`tools` list with each tool's name and arguments). The model decides which tool to call. The `ask_user` tool is always included and works even when both toggles are off.
- Only allowed tools are sent: with the **فایل** toggle on, the file tools (`read_file`, `write_file`, `edit_file`, `list_dir`, `make_dir`, skill tools, and the app-control tools); with the **اینترنت** toggle on, three web tools (`search_web`, `fetch_url`, `get_weather`).
- The app runs the tool call from the model and sends the result back with the `tool` role. This repeats up to 6 rounds until the model writes a final answer.
- All local-mode rules also apply here: access only inside the working folder (plus the app's own `tools` folder for self-editing), settings and history files are blocked, an approval prompt appears for writing and editing, and a backup is made before each change.
- Before applying a change, the approval prompt shows a summary: the first lines of content for a new file, removed (-) and added (+) lines for a replacement, and old and new text for an edit.
- If a tool is not allowed or an argument is invalid, the app sends an error message back to the model so it can try again.
- Local Ollama models call tools with `[[FILE_TOOL]]` and `[[WEB_TOOL]]` text blocks, as before.

## Command queue, jumps, and standing permissions

- While the AI is replying, the input box stays enabled. Type the next message and press Enter to add it to the queue; the send button changes to "افزودن به صف" (add to queue).
- Queued commands are numbered 1, 2, 3, ... in the panel above the input box. Pending commands have Edit and Delete buttons (or double-click the row) and can be changed while the current answer is still running. The next command starts automatically when the current one finishes.
- Stop pauses the current task and leaves pending commands queued; "ادامهٔ صف" or typing "ادامه بده" resumes them, and "پاک کردن صف" clears the queue.
- Edit/delete with text: "فرمان ۲ را حذف کن" removes command 2; "دستور ۳ را ویرایش کن" opens the edit dialog; "فرمان ۳ را ویرایش کن به: متن جدید" replaces it inline. Only pending commands can be edited or deleted, and numbering updates after a delete.
- Jump: type "برو به فرمان ۴" (or "برو به ۴", "از مرحله ۲ دوباره اجرا کن", "goto 4"). After the current command finishes, execution jumps to command 4 and skipped commands are marked as skipped.
- Loop: type "۳ بار پرش کن به ۴" (or "3 times jump to 4", "jump to 4 3 times", "فرمان 4 را 3 بار اجرا کن"). The segment from command 4 to the end of the queue runs three times in total. The same jump typed while idle restarts the finished queue from the target.
- "ادامه بده" (continue): resumes a paused queue with pending commands; if the queue is finished, reruns the last command with a hint to continue from the last option/step of the previous answer; if there is no queue, tells the model to continue the previous answer from its last option/step. If you type "ادامه بده" while the app is still stopping, it is remembered and applied as soon as the stopped task finishes.
- The two top-bar toggles (**اینترنت** and **فایل**) are the standing permissions. **اینترنت** is one unified permission for both online AI and web tools; when the online API is not configured it enables web only and reminds you to complete online settings. When **فایل** is on, ordinary project file writes/edits, commands, winget actions, and opening paths run without another approval dialog; when it is off, file and command tools are not offered to the model.
- Editing the app's own source (`write_file`/`edit_file` inside `tools`) and creating, editing, or toggling skills **always** show a separate yes/no approval dialog with a change preview, even when **فایل** is on. If you answer No, nothing changes.
- Safe self-upgrade cycle: before the first source edit in a command, the current `tools` folder is committed to git (that folder only; unrelated changes elsewhere stay untouched). If the commit cannot be made, the edit is refused. When the command finishes, all Python files are syntax-checked and the `tests/` suite is run; on failure or cancellation, all self-upgrade edits are rolled back to that commit and their backup entries are discarded. On success the changes stay and a message tells you to restart the app to activate the new version.
- When internet is off and a message asks for a web search or page read, the app does not ask for approval and does not invent an answer: it replies "دسترسی اینترنت ندارم" (I have no internet access) with a hint to turn on the "اینترنت" toggle. A direct web tool call is also rejected with the same message.
- The app's own source folder (`tools`, including `tools/editor.py`) is readable and writable from any working folder, so the assistant can edit its own code; settings files, chat history, and the backup folder remain blocked.
- The "فعالیت فعلی" strip below the top bar shows what is executing right now (the queue command or the exact tool and its target). Tool output is also shown in the chat.
- Repeated identical tool/command errors are displayed only once in the chat and once in the steps panel.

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
- The model uses `list_skills`, `write_skill`, and `set_skill_enabled` to search, create or edit, and enable or disable skills. Skill writes and changes always show a preview and a separate approval dialog, even when file access is on.
- Example: `tools/skills/short-answer.md`.

## Asking the user a question

- When information is missing or an important choice must be made, the model can call `ask_user` instead of guessing.
- In online mode the tool is sent in the API tool list. Local models write a `[[FILE_TOOL]]` block with `{"tool": "ask_user", "question": "..."}` or `[[ask_user]]...[[/ask_user]]`.
- The "پرسش دستیار" dialog shows the question right-to-left and uses the same RTL-aware input for the answer. Send with the button or Enter, add a line with Shift+Enter, and cancel with the button, Esc, or closing the window.
- The answer goes back to the model so it can continue the task; the question and answer are recorded in the chat and history. Cancelling returns an error to the model instead of hanging the task.
- `ask_user` needs neither the file nor the internet toggle.

## Persian and RTL display

- Tk 8.6 shapes Persian glyphs correctly, but the base direction of each paragraph must be set. The app puts an invisible RLM at the start of every Persian line so word order, paths, URLs, parentheses, and percentages display correctly.
- Pure English or code lines such as `print("ok")` are left untouched and stay left-to-right.
- In the input box the mark is added while typing or pasting on each Persian line and stripped when the message is sent, copied, or stored, so saved and model-bound text stays clean.
- The same helpers cover chat bubbles, task steps, queue rows, the activity strip, and the folder label. Text copied from the chat is placed on the clipboard without invisible marks.

## Tests

The tests use only the Python standard library and need no API key or internet access. Run them from the project root:

```
python -m unittest discover -s tests
```

- On Linux, run the same command with `python3`.
- Tests live in `tests/`: file guard and paths (`test_editor_guard.py`), backup and restore (`test_editor_backup.py`), online tools, failover, streaming, and approval prompt text (`test_online_tools.py`), command queue, jumps/loops, internet permission, and error dedupe (`test_command_queue.py`), skills (`test_skill_tools.py`), conversations (`test_conversations.py`), RTL display, `ask_user`, and explicit self-edit/skill approval (`test_rtl_ask_approval.py`), and self-upgrade safety: checkpoint commit, test validation, and automatic rollback (`test_self_upgrade.py`).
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
