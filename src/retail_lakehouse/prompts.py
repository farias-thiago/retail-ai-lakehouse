"""The prompt versions the dbt project uses right now, read from the prompt macros."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = {
    "er": ("dbt/macros/prompts/er_judge_prompt.sql", "er_judge_prompt_version"),
    "reviews": ("dbt/macros/prompts/review_extract_prompt.sql", "review_extract_prompt_version"),
}


def current_version(use_case: str) -> str:
    path, macro = PROMPTS[use_case]
    text = (ROOT / path).read_text()
    m = re.search(r"\{%\s*macro\s+" + macro + r"\(\)\s*%\}(.+?)\{%\s*endmacro\s*%\}", text)
    if not m:
        raise ValueError(f"{macro} not found in {path}")
    return m.group(1).strip()
