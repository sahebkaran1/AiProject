# AIPROJECT — Persian AI Desktop Assistant (Chat, Tools & MetaTrader 5)

[![Tests](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml/badge.svg)](https://github.com/sahebkaran1/AiProject/actions/workflows/tests.yml)

AIPROJECT is a Persian-language desktop AI assistant built with Python and Tkinter. It works with local Ollama models and with online OpenAI-compatible APIs. It supports streaming replies, native tool calling for online models, **in-chat** multiple-choice questions with clickable options and a free-text «توضیح کاربر» option, image attachments, clickable suggestions, a numbered command queue with jumps and loops, standing permissions, chat memory, reusable skills, safe self-upgrade, and complete **MetaTrader 5 / MQL5** tooling: inspect the MT5 installation, open the terminal and MetaEditor, list/read/write/edit MQL5 source files, compile Expert Advisors, and run Strategy Tester backtests. It runs on Windows and Linux, and its unit tests need no API key or internet access.

**English** | **فارسی:** [README.md](README.md)

## Contents

- [Features](#features)
- [Run on Windows](#run-on-windows)
- [Run on Linux](#run-on-linux)
- [Ollama models](#ollama-models)
- [Online API settings](#online-api-settings)
- [Native tool calling for online models](#native-tool-calling-for-online-models)
- [MetaTrader 5 and MQL5](#metatrader-5-and-mql5)
- [Asking the user a question in the chat](#asking-the-user-a-question-in-the-chat)
- [Command queue, jumps, and standing permissions](#command-queue-jumps-and-standing-permissions)
- [Streaming replies](#streaming-replies)
- [Retry on temporary network errors](#retry-on-temporary-network-errors)
- [Chat memory](#chat-memory)
- [Skills](#skills)
- [Persian and RTL display](#persian-and-rtl-display)
- [Tests](#tests)
- [Saved files (not in git)](#saved-files-not-in-git)
- [Project structure](#project-structure)
- [License](#license)

## Features

- The active model is shown in the top bar.
- Two top-bar toggles: "اینترنت" (online AI and web tools together) and "فایل" (files, commands, and MT5).
- Chat memory and reusable skills.
- Simple questions are answered directly; complex tasks are split into small steps.
- Streaming replies: the answer appears in the chat window as it arrives.
- Native tool calling for online models.
- Numbered command queue: type the next commands while the AI is answering, edit or delete pending ones, and they run one after another.
- Queue jumps and loops: "برو به فرمان ۴" (go to command 4), "از مرحله ۲ دوباره اجرا کن" (rerun from step 2), or "۳ بار پرش کن به ۴" (jump to command 4 three times).
- Text edit/delete commands: "فرمان ۲ را حذف کن" or "دستور ۳ را ویرایش کن به: متن جدید".
- Human-like replies: when internet is off and you ask for a web search, the app plainly replies "دسترسی اینترنت ندارم" (I have no internet access); "ادامه بده" resumes a paused queue or continues the last option/step of the previous answer.
- Repeated error messages are shown only once.
- **In-chat questions:** when the assistant needs more information it calls `ask_user`. The question is shown as a «پرسش» bubble inside the chat, with numbered clickable option buttons and a final **«توضیح کاربر»** (user explanation) button for a custom typed answer. Clicking an option or sending a typed answer immediately resumes the waiting task.
- Image analysis: use the "ارسال عکس" button to attach an image file, or paste an image from the clipboard with Ctrl+V (or Ctrl+Shift+V / right-click → "چسباندن عکس از کلیپ‌بورد"). A preview appears above the input before sending; images are sent to vision-capable online models as `image_url` content parts and to local Ollama models in the `images` array.
- Clickable suggestions: the "پیشنهادهای بعدی:" suggestions under each answer are shown as buttons; clicking one sends that suggestion as the next user request (or answers a waiting question / queues it while a task is running).
- **MetaTrader 5 and MQL5:** open MetaTrader 5 or configure its folders from the **منو** menu. The assistant can check MT5 status, list/read/write/edit MQL5 files, open MetaEditor, compile `.mq5` sources, and run Strategy Tester backtests and return a report summary.
- Self-code editing: the `tools` folder (including `tools/editor.py`) is writable from any working folder so the assistant can improve itself. Editing the app's own source and creating, editing, or toggling skills always show a separate approval dialog with a preview, even when file access is on.
- Standing permissions: with the top-bar access toggles on, ordinary tasks run without asking again; the current-activity strip shows exactly what is executing.
- Correct Persian/RTL display: the input box, chat bubbles, steps, queue rows, question option buttons, and labels keep Persian word order (paths, URLs, parentheses, and percentages) right-to-left while English/code lines stay left-to-right. Invisible display marks are stripped from sent, stored, and copied text.

## Run on Windows

1. Install Python 3.12 from python.org and tick **Add python.exe to PATH**. Tkinter comes with it.
2. Install Ollama from ollama.com and keep it running.
3. Pull a model, for example:

   ```
   ollama pull qwen2.5:7b
   ```

4. Run the app: double-click `tools\editor.cmd`, or use a terminal:

   ```
   python tools\editor.py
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
- Only allowed tools are sent: with the **فایل** toggle on, 23 file/skill/user-info and MetaTrader 5 tools are sent (`read_file`, `write_file`, `edit_file`, `list_dir`, `make_dir`, `list_installed_apps`, `open_path`, `run_command`, `winget_install`, `winget_uninstall`, `list_skills`, `write_skill`, `set_skill_enabled`, `save_user_info`, and 9 MT5 tools); with the **اینترنت** toggle on, three web tools (`search_web`, `fetch_url`, `get_weather`) are also sent. That is 27 tools with `ask_user` and 26 without it.
- The app runs the tool call from the model and sends the result back with the `tool` role. This repeats up to 6 rounds until the model writes a final answer.
- All local-mode rules also apply here: access only inside the working folder (plus the app's own `tools` folder for self-editing), settings and history files are blocked, an approval prompt appears for writing and editing, and a backup is made before each change. MT5 tools stay inside the MQL5 folder and follow their own safety rules (see below).
- Before applying a change, the approval prompt shows a summary: the first lines of content for a new file, removed (-) and added (+) lines for a replacement, and old and new text for an edit.
- If a tool is not allowed or an argument is invalid, the app sends an error message back to the model so it can try again.
- Local Ollama models call tools with `[[FILE_TOOL]]` and `[[WEB_TOOL]]` text blocks, as before.

## MetaTrader 5 and MQL5

### Menu and settings

- The **منو** menu has two new entries: **«باز کردن MetaTrader 5»** (open MetaTrader 5) and **«تنظیمات MetaTrader 5»** (MetaTrader 5 settings).
- The settings dialog has three folder fields: install folder (`terminal64.exe`), data folder (which contains `MQL5`), and the `MQL5` folder. Buttons: **ذخیره** (save), **بستن** (close), **پر کردن از تشخیص خودکار** (fill from auto-detection), and **باز کردن MetaTrader 5** (open MetaTrader 5). It also shows the detected terminal and MQL5 status. Empty fields mean auto-detection.
- Settings are saved in `tools/mt5_config.json`. That file and the `tools/mt5_backups/` and `tools/mt5_runs/` folders are not tracked in git.

### Auto-detection

When settings are empty, the app finds MetaTrader 5 in this order:

1. Environment variables `MT5_TERMINAL_DIR`, `MT5_PATH`, or `MT5_DIR` (a folder or the `terminal64.exe` file).
2. AppData folders such as `MetaTrader 5` or `Alpari_MT5`.
3. `origin.txt` files under `%APPDATA%\MetaQuotes\Terminal\*`, which map the install folder to its data folder (UTF-16LE or UTF-8).
4. A shallow scan of AppData folders and Program Files / LocalAppData Programs.

- The MQL5 folder comes from `origin.txt` or the data folder. In portable installs where the data folder is the terminal folder itself, portable mode is detected and `/portable` is added to terminal launches and backtests.

### MT5 tools

| Tool | Purpose | Approval |
|---|---|---|
| `mt5_status` | Check MT5 on this computer: install folder, `terminal64.exe`, MetaEditor, data folder, MQL5 folder, portable mode | No separate approval |
| `open_mt5` | Open the MetaTrader 5 terminal | Approval prompt |
| `open_metaeditor` | Open MetaEditor, optionally with an `.mq5`/`.mqh` source file | Approval prompt |
| `list_mt5_files` | List folders and files inside the MQL5 folder (optional extension filter and recursive) | No separate approval |
| `read_mt5_file` | Read a text MQL5 file (UTF-8, UTF-16, or cp1256; binary files are rejected) | No separate approval |
| `write_mt5_file` | Create or replace an `.mq5`/`.mqh` file, backing up the existing file first | Approval prompt |
| `edit_mt5_file` | Replace the first match of old text in an `.mq5`/`.mqh` file, preserving encoding and making a backup | Approval prompt |
| `compile_mql5` | Compile an `.mq5` file with `MetaEditor64.exe` and report errors and the resulting `.ex5` | Approval prompt |
| `run_mt5_backtest` | Run a Strategy Tester backtest for a compiled `.ex5` | Approval prompt |

- All MT5 tools are gated by the **فایل** (file) toggle: when it is off, they require the file-access grant prompt. When it is on, ordinary MT5 work runs without another approval dialog (like other file work); read-only MT5 tools never show an approval dialog of their own.
- Writing and editing are limited to `.mq5` and `.mqh` files inside the MQL5 folder. Paths outside MQL5 or containing `..` are rejected. Writes are atomic (temp file then replace) and an existing file is backed up under `tools/mt5_backups/`.
- Reading is limited to text files up to 500,000 bytes and listings to 400 entries; long output is clipped.

### Compiling MQL5

- Command: `MetaEditor64.exe /compile:<file.mq5> /inc:<MQL5 folder> /log:<log file>`.
- The log (usually UTF-16LE) is stored in `tools/mt5_runs/` and parsed: the `Result: N errors, M warnings` summary and `: error` lines are extracted, and the summary takes precedence over a non-zero exit code.
- Compilation succeeds only when there are zero compile errors and the `.ex5` file was produced. The default timeout is 120 seconds (1 to 600) and Stop cancels it.

### Strategy Tester backtests

- The Expert Advisor must already be compiled with `compile_mql5`; the `.ex5` must be under `MQL5\Experts`. If only the `.mq5` exists, the error tells the model to compile first.
- The app writes a `[Tester]` INI file under `tools/mt5_runs/` and runs `terminal64.exe /config:<ini>` (with `/portable` for portable installs).
- Parameters: `expert` (for example `MyEA` or `Experts\MyEA.mq5`), `symbol` (default `EURUSD`), `period` (`M1`, `M5`, `M15`, `H1`, `H4`, `D1`; default `H1`), `from` and `to` (`YYYY.MM.DD`; default one year ago to today), `deposit` (default 10000), `currency` (default `USD`), `leverage` (for example `1:100`; default `1:100`), `model` (0 to 4: every tick, 1-minute OHLC, open prices, math calculations, real ticks; default 1), `optimization` (0 to 3; default 0 = off), `criterion` (0 to 7), and `timeout` (1 to 3600 seconds; default 600).
- INI keys include `Expert`, `Symbol`, `Period`, `Model`, `FromDate`, `ToDate`, `Deposit`, `Currency`, `Leverage`, `ExecutionMode=0`, `Optimization`, `OptimizationCriterion`, `ForwardMode=0`, `Report`, `ReplaceReport=1`, `ShutdownTerminal=1`, and `Visual=0`.
- The app finds the generated report in the data folder (`.htm`/`.html` for a normal backtest and `.xml` for optimization) and returns the report path plus a summary of key metrics (such as Total Net Profit, Profit Factor, Total Trades, maximal balance drawdown, and Sharpe Ratio). If no report is produced, it returns an error.

## Asking the user a question in the chat

- When information is missing or an important choice must be made, the model can call `ask_user` instead of guessing.
- In online mode the tool is always sent in the API tool list. Local models write a `[[FILE_TOOL]]` block with `{"tool": "ask_user", "question": "..."}` or `[[ask_user]]...[[/ask_user]]`.
- The question is shown **inside the chat window** as a «پرسش» bubble; no separate question dialog opens.
- Choices come from either the `options` argument (2 to 8 choices) or numbered/bulleted lines in the question text (for example `چه تخصصی داری؟ 1. رایانه 2. آرایشگری 3. رانندگی`, including Persian digits). The bubble shows the clean question text without the numbered list.
- Each option appears as a numbered clickable button under the question. Clicking an option immediately records the answer, disables the buttons, highlights the chosen option, adds a «شما» (you) bubble, and automatically resumes the waiting task.
- The last option is always **«توضیح کاربر»** (user explanation), numbered after the choices. Clicking it only focuses the input box at the bottom for a custom answer; typing the answer and pressing **«ارسال پاسخ»** (send answer) or Enter — or clicking a suggestion — records it and resumes the task. While a question is waiting, the send button label changes to «ارسال پاسخ».
- If the question has no choices, only the input box is needed and the typed answer resumes the task.
- Stop (or closing the window or finishing the task) cancels the pending question and returns a cancellation error to the model; it never hangs the app.
- The question and answer are recorded in chat history only when answered. `ask_user` needs neither the file nor the internet toggle and is always available.

## Command queue, jumps, and standing permissions

- While the AI is replying, the input box stays enabled (unless a question is waiting for an answer). Type the next message and press Enter to add it to the queue; the send button changes to "افزودن به صف" (add to queue).
- Queued commands are numbered 1, 2, 3, ... in the panel above the input box. Pending commands have Edit and Delete buttons (or double-click the row) and can be changed while the current answer is still running. The next command starts automatically when the current one finishes.
- Stop pauses the current task and leaves pending commands queued; "ادامهٔ صف" or typing "ادامه بده" resumes them, and "پاک کردن صف" clears the queue.
- Edit/delete with text: "فرمان ۲ را حذف کن" removes command 2; "دستور ۳ را ویرایش کن" opens the edit dialog; "فرمان ۳ را ویرایش کن به: متن جدید" replaces it inline. Only pending commands can be edited or deleted, and numbering updates after a delete.
- Jump: type "برو به فرمان ۴" (or "برو به ۴", "از مرحله ۲ دوباره اجرا کن", "goto 4"). After the current command finishes, execution jumps to command 4 and skipped commands are marked as skipped.
- Loop: type "۳ بار پرش کن به ۴" (or "3 times jump to 4", "jump to 4 3 times", "فرمان 4 را 3 بار اجرا کن"). The segment from command 4 to the end of the queue runs three times in total. The same jump typed while idle restarts the finished queue from the target.
- "ادامه بده" (continue): resumes a paused queue with pending commands; if the queue is finished, reruns the last command with a hint to continue from the last option/step of the previous answer; if there is no queue, tells the model to continue the previous answer from its last option/step. If you type "ادامه بده" while the app is still stopping, it is remembered and applied as soon as the stopped task finishes.
- The two top-bar toggles (**اینترنت** and **فایل**) are the standing permissions. **اینترنت** is one unified permission for both online AI and web tools; when the online API is not configured it enables web only and reminds you to complete online settings. When **فایل** is on, ordinary project file writes/edits, commands, winget actions, opening paths, and MT5 work run without another approval dialog; when it is off, file and command tools are not offered to the model.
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

## Persian and RTL display

- Tk 8.6 shapes Persian glyphs correctly, but the base direction of each paragraph must be set. The app puts an invisible RLM at the start of every Persian line so word order, paths, URLs, parentheses, and percentages display correctly.
- Pure English or code lines such as `print("ok")` are left untouched and stay left-to-right.
- In the input box the mark is added while typing or pasting on each Persian line and stripped when the message is sent, copied, or stored, so saved and model-bound text stays clean.
- The same helpers cover chat bubbles, task steps, queue rows, the activity strip, question option buttons, and the folder label. Text copied from the chat is placed on the clipboard without invisible marks.

## Tests

The tests use only the Python standard library and need no API key or internet access. Run them from the project root:

```
python -m unittest discover -s tests
```

- On Linux, run the same command with `python3`.
- The suite contains 408 tests (one is skipped depending on the system). Tests live in `tests/`: file guard and paths (`test_editor_guard.py`), backup and restore (`test_editor_backup.py`), online tools, failover, streaming, and approval prompt text (`test_online_tools.py`), command queue, jumps/loops, internet permission, and error dedupe (`test_command_queue.py`), skills (`test_skill_tools.py`), conversations (`test_conversations.py`), RTL display, question option parsing, and explicit self-edit/skill approval (`test_rtl_ask_approval.py`), in-chat question UI with clickable options, typed free-text answers, and Stop cancellation (`test_ask_user_chat_ui.py`), MetaTrader 5 tools from detection and path safety to write/edit/compile/backtest and approvals (`test_mt5_tools.py`), and self-upgrade safety: checkpoint commit, test validation, and automatic rollback (`test_self_upgrade.py`).
- The online tests use a local sample server and do not connect to the outside network. The MT5 tests use fake folder trees and mocked processes and never launch a real terminal or MetaEditor.

## Saved files (not in git)

If you move the project to another machine, copy these files too:

- `tools/online_config.json` — services and API keys
- `tools/chat_history.json` — chat memory
- `tools/skills_config.json` — active skills
- `tools/mt5_config.json` — manual MetaTrader 5 paths (optional; empty means auto-detection)
- `tools/mt5_backups/` — backups of MQL5 files before changes
- `tools/mt5_runs/` — compile logs and backtest INI/report files

## Project structure

- `tools/editor.py` — main app (Tkinter), including chat, tools, and MetaTrader 5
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
