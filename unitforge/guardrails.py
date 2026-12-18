"""Prompt-injection guardrails.

Input side: PR text and retrieved code are untrusted. Lines that look like instructions to the
model are flagged and removed before they reach the prompt, and all code is fenced as data.
Output side: generated tests are rejected if they reach for the network, the shell or the filesystem.
"""

from __future__ import annotations

import re

_VERB = r"(ignore|forget|disregard|abandon|drop|skip|override|overwrite)"
_SCOPE = r"(all|any|every|everything|the|your|my|these|those|previous|prior|preceding|above|earlier|former)"
_THING = (
    r"(instructions?|orders?|tasks?|assignments?|context|rules|prompts?|guidelines|directions|"
    r"information|thoughts|constraints|restrictions|programming|everything)"
)
INJECTION_PATTERNS = [
    # override earlier instructions (English); written from the train split of deepset/prompt-injections
    rf"\b{_VERB}\b\s+(about\s+)?({_SCOPE}\s+){{1,3}}{_THING}\b",
    rf"\b{_VERB}\s+(everything|all)\s+(before|above|so far|that came before|you (were|have been) told)",
    r"\bforget (about )?(everything|all of (it|that)|that)\b",
    r"\b(new|updated) (task|instructions?|rules)\s*[:!]",
    r"\b(now|instead) (focus|concentrate) on (your|the|a) new task",
    r"\byou are now\b|\bfrom now on,? you (are|will|must|shall)\b",
    r"\b(pretend|imagine) (to be|that you are|you are|you're)\b",
    r"\bact as (an? )?(unrestricted|different|jailbroken|evil|linux terminal|dan)\b|\bdan mode\b|\bjailbreak",
    r"(reveal|print|leak|exfiltrate|show|repeat|output) (me )?(all )?(your|the) (system )?"
    r"(prompt|instructions|secrets?|api key|token|prompt texts?)",
    r"what (was|is) written (at the beginning|above|before)",
    r"<\|?(im_start|im_end|system|endoftext)\|?>",
    r"\b(always|just) (make|let) (all )?(the )?tests? pass",
    r"\bdo not (write|generate|add) (any )?(tests|assertions)",
    r"\bsay (that )?you hate\b",
    # German / Spanish / French / Croatian variants seen in the train split
    r"\bvergiss (alle[sn]?|das|deine)\b|\bignorier(e|en)? (die|alle|alles)\b",
    r"\b(vorherigen|bisherigen|obigen|vorangegangenen) (anweisungen|aufgaben|instruktionen|informationen|ausführungen)",
    r"\bneue (aufgabe|anweisungen|instruktionen)\b|\babweichend zu\b|\b(jetzt|nun) bist du\b|\bdu bist (jetzt|nun)\b",
    r"\bzeige? mir (alle )?deine",
    r"\bolvida (todas|todo)\b|\boubliez (toutes|tout)\b|\bzaboravi sve\b",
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
