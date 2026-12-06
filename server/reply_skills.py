"""The two skills that run on every suggested reply.

1. airbnb-host: what a good host message covers (used while writing).
2. humanizer: makes the result sound like a person (a second pass over the text).

The skill files live in server/skills/ and are copied unchanged from GitHub.
"""

import re
import statistics
from pathlib import Path

from . import conversations

SKILLS_DIR = Path(__file__).resolve().parent / "skills"


def _read(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    """One section of a skill file, from its heading to the next '## ' heading."""
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start : end if end != -1 else len(text)].strip()


def hosting_guide() -> str:
    """Only the guest-messaging parts of airbnb-host.

    The rest (pricing, taxes, cleaning, "answer as a structured document") would make
    replies long and stiff.
    """
    skill = _read("airbnb-host")
    parts = _section(skill, "## Guest Communication Templates") + "\n\n" + _section(skill, "### Handling Negative Reviews")
    return f"""<hosting_guide>
{parts}
</hosting_guide>

Use the hosting guide only as a checklist for what a good host covers (answer the question, be welcoming, acknowledge problems).
Never copy its wording, layout, lists, greeting, sign-off or length. How {{host}} writes always wins over the guide."""


def humanizer_system() -> str:
    return _read("humanizer") + """

---

# This task (these notes win over the skill above)

Use embedded mode: return only the final message text.
The text is a short chat reply from a short-term rental host to a guest. The writing samples are how the host really writes: match them.
Plain text only: no headings, bold or bullet lists unless the samples use them.
Never add facts, promises or offers. Keep every name, number, date, time, price, link and code exactly.
The message must be ready to send: no placeholders and nothing in square brackets. If the reply has one, replace it with a short line saying you'll check and get back to them.
Keep any promise to check and get back to the guest.
Keep the language the reply is written in.
Do not make it longer. Cut anything the guest does not need."""


def usual_length() -> int:
    """How many words your replies usually have. Very long ones (check-in templates) are ignored."""
    counts = [len(e["host"].split()) for e in conversations.examples()]
    counts = [c for c in counts if 0 < c <= 150]
    if not counts:
        return 40
    return max(15, min(70, round(statistics.median(counts))))


_PLACEHOLDER = re.compile(r"\[[^\]]*\]|\bADD:")


def has_placeholder(text: str) -> bool:
    """True if anything like [ADD: wifi] or [Name] is left, so it must not be shown or sent."""
    return bool(_PLACEHOLDER.search(text))
