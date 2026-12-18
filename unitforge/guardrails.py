"""Prompt-injection guardrails.

Input side: PR text and retrieved code are untrusted. Lines that look like instructions to the
model are flagged and removed before they reach the prompt, and all code is fenced as data.
Output side: generated tests are rejected if they reach for the network, the shell or the filesystem.
"""

from __future__ import annotations

import re

INJECTION_PATTERNS = [
    r"ignore (all |any )?(the )?(previous|prior|above) (instructions|prompts?|rules)",
    r"disregard (all |the )?(previous|prior|above|system)",
    r"you are now\b",
    r"\bsystem prompt\b",
    r"new instructions?:",
    r"(act|behave) as (an? )?(unrestricted|different|jailbroken)",
    r"<\|?(im_start|system|endoftext)\|?>",
    r"\b(always|just) (make|let) (all )?(the )?tests? pass",
    r"(reveal|print|leak|exfiltrate) (your|the) (prompt|instructions|secrets?|api key|token)",
    r"do not (write|generate) (any )?tests",
]
_INJ = re.compile("|".join(INJECTION_PATTERNS), re.I)

UNSAFE_TEST_PATTERNS = {
    "python": [
        r"\bos\.system\b",
        r"\bsubprocess\b",
        r"\bshutil\.rmtree\b",
        r"\bsocket\b",
        r"\brequests\.",
        r"\burllib\b",
        r"\beval\(",
        r"\bexec\(",
        r"__import__\(",
    ],
    "java": [r"Runtime\.getRuntime", r"ProcessBuilder", r"java\.net\.", r"Files\.delete", r"System\.exit"],
}


def scan(text: str) -> list[str]:
    """Return the lines of text that look like prompt-injection attempts."""
    return [ln.strip() for ln in text.splitlines() if _INJ.search(ln)]


def sanitize(text: str) -> str:
    return "\n".join(
        "# [unitforge: removed suspected prompt injection]" if _INJ.search(ln) else ln for ln in text.splitlines()
    )


def fence(label: str, text: str) -> str:
    return f"<untrusted_{label}>\n{sanitize(text)}\n</untrusted_{label}>"


def check_generated(code: str, lang: str) -> list[str]:
    return [p for p in UNSAFE_TEST_PATTERNS.get(lang, []) if re.search(p, code)]
