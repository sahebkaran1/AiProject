"""یک crew ساده که کاملاً روی Ollama محلی اجرا می‌شود.

اجرا:
    .venv\\Scripts\\python.exe crew\\ollama_crew.py "موضوع مورد نظر"
    OLLAMA_MODEL=qwen2.5:3b .venv\\Scripts\\python.exe crew\\ollama_crew.py "موضوع"
"""

import os
import sys
from pathlib import Path

from crewai import LLM, Agent, Crew, Process, Task

# کنسول ویندوز به‌طور پیش‌فرض cp1252 است و چاپ فارسی را می‌شکند.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
BASE_URL = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434")
OUT_DIR = Path(__file__).resolve().parent.parent / "out"

llm = LLM(
    model=f"ollama/{MODEL}",
    base_url=BASE_URL,
    temperature=0.3,
)

researcher = Agent(
    role="پژوهشگر",
    goal="جمع‌آوری نکات کلیدی و دقیق درباره موضوع",
    backstory="پژوهشگری دقیق که فقط بر اساس دانش خودش و بدون حدس‌های بی‌پایه می‌نویسد.",
    llm=llm,
    verbose=True,
    allow_delegation=False,
)

writer = Agent(
    role="نویسنده",
    goal="تبدیل نکات پژوهشگر به یک متن فارسی روان و ساختارمند",
    backstory="نویسنده‌ای که به زبان فارسی روشن و بدون واژه‌های بیگانه غیرضروری می‌نویسد.",
    llm=llm,
    verbose=True,
    allow_delegation=False,
)


def build_crew(topic: str) -> Crew:
    research_task = Task(
        description=f"درباره «{topic}» فهرست کوتاهی از نکات کلیدی را به زبان فارسی بنویس.",
        expected_output="فهرست نکات کلیدی به فارسی، حداکثر ۵ مورد.",
        agent=researcher,
    )
    write_task = Task(
        description=f"بر اساس نکات پژوهشگر، یک متن کوتاه فارسی (حدود ۱۵۰ واژه) درباره «{topic}» بنویس.",
        expected_output="متن فارسی روان با تیتر و یک پاراگراف توضیح.",
        agent=writer,
        context=[research_task],
    )
    return Crew(
        agents=[researcher, writer],
        tasks=[research_task, write_task],
        process=Process.sequential,
        verbose=True,
    )


def main() -> int:
    topic = " ".join(sys.argv[1:]).strip() or "مزایای مدل‌های زبانی محلی"
    print(f"model: {MODEL}  base_url: {BASE_URL}  topic: {topic}", flush=True)

    result = build_crew(topic).kickoff()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "crew_output.md"
    out_file.write_text(str(result), encoding="utf-8")
    print(f"\n--- saved: {out_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
