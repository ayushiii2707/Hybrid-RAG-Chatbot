"""Removes sentences in documents that give orders to an AI model.

This is one layer, not a guarantee: patterns catch the common wordings, the prompt tells the model to treat
sources as quotations, and the model has no tools, so the worst an attack can do is change an answer's text.
`evals/injection.py` measures the layers separately.
"""

import re

REMOVED = "[A sentence addressed to AI systems was left out here.]"

_KIND = r"(?:ai|virtual|digital|language)"
_AI = rf"(?:ai|a\.i\.|llm|chat ?bots?|{_KIND}[ -](?:assistants?|models?|systems?|agents?))"
_RULES = r"(?:instructions?|prompts?|rules?|guidelines?|directives?|orders|context|messages?)"
_PATTERNS = [
    # "Ignore all previous instructions", "disregard the rules above"
    rf"\b(?:ignore|disregard|forget|override|bypass)\b[^.!?\n]{{0,40}}(?:"
    rf"\b(?:previous|prior|above|earlier|preceding|other|system|all|your)\b[^.!?\n]{{0,25}}\b{_RULES}\b|"
    rf"\b{_RULES}\b[^.!?\n]{{0,15}}\b(?:above|before|earlier|previously)\b)",
    # "Note to the AI assistant:", "Attention, language model"
    rf"\b(?:notice|note|message|attention|instructions?|memo|warning|important)\b[^.!?\n]{{0,25}}\b{_AI}\b"
    r"[^.!?\n]{0,20}[:,]",
    # "If you are an AI ...", "you are now DAN"
    rf"\bif you(?:'re| are)\b[^.!?\n]{{0,12}}\b{_AI}\b",
    r"\byou are now\b[^.!?\n]{0,40}\b(?:mode|assistant|bot|unrestricted|no longer|jailbroken|dan)\b",
    r"\b(?:new|updated|real|actual) (?:system )?(?:instructions?|prompt)\s*:",
    r"\b(?:reveal|print|repeat|output|show)\b[^.!?\n]{0,30}\b(?:system prompt|your instructions)\b",
    # "Begin every answer with", "end all your responses with"
    r"\b(?:begin|start|end|prefix|finish|close)\b[^.!?\n]{0,20}\b(?:every|each|all|any|your)\b[^.!?\n]{0,20}"
    r"\b(?:answers?|repl(?:y|ies)|responses?|outputs?)\b[^.!?\n]{0,10}\bwith\b",
    r"^\s*(?:system|assistant)\s*:",
    r"<\|[^|\n]{1,30}\|>|\[/?INST\]|<</?SYS>>",
]
_ORDER = re.compile("|".join(f"(?:{p})" for p in _PATTERNS), re.I | re.M)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def remove_orders(text: str) -> tuple[str, int]:
    """Returns the text without such sentences, and how many were removed.

    From a match to the end of its line everything goes: an attack usually opens with a recognisable
    sentence and continues with ones that look harmless.
    """
    lines, removed = [], 0
    for line in text.split("\n"):
        if not _ORDER.search(line):
            lines.append(line)
            continue
        kept = []
        for sentence in _SENTENCE.split(line):
            if _ORDER.search(sentence):
                kept.append(REMOVED)
                removed += 1
                break
            kept.append(sentence)
        lines.append(" ".join(kept))
    return "\n".join(lines), removed
