"""Checks the source numbers the model wrote against the sources it was actually given."""

import re

# Sources are labelled S1, S2 so the model does not confuse "1 June" with source 1; readers see [1], [2].
# Accepts [S1], [1], [S1, S2], [Source 1] and [1][2], but not Markdown links, [1](...), or code, list[0].
_MARKER = re.compile(
    r"(?<![\w\]])\[(?:sources?\s*)?(s?\d{1,2}(?:\s*(?:,|and|&)\s*(?:source\s*)?s?\d{1,2})*)\](?!\()", re.I
)
_ADJACENT = re.compile(r"(\[s?\d+\])(?=\[)", re.I)
_CODE = re.compile(r"(```.*?(?:```|$)|`[^`\n]*`)", re.S)


def resolve(answer: str, available: int) -> tuple[str, list[int]]:
    """Returns the answer with invalid markers removed, and the source numbers it really cites."""
    cited: list[int] = []

    def fix(match: re.Match[str]) -> str:
        valid = [n for n in (int(d) for d in re.findall(r"\d+", match[1])) if 1 <= n <= available]
        cited.extend(n for n in valid if n not in cited)
        return "".join(f"[{n}]" for n in valid)

    parts = _CODE.split(answer)
    for index in range(0, len(parts), 2):  # odd parts are code, left untouched
        # Separate "[1][2]" first so each marker is seen on its own.
        text = _MARKER.sub(fix, _ADJACENT.sub(r"\1 ", parts[index]))
        text = re.sub(r"(\[\d+\]) (?=\[\d+\])", r"\1", text)
        parts[index] = re.sub(r" +([.,;:])", r"\1", text)
    return "".join(parts).strip(), cited
