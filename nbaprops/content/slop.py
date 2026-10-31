"""AI-writing tells ("slop") in post text. A reader on Reddit caught these in our posts (2026-10-31): "2-2, a split",
"So this is a back to back, which is the thing to watch", "DraftKings sits at 6.5, a different bet". The morning agent
runs this on every draft and rewrites flagged lines; `fix` removes em dashes from every stored post.

    python -m nbaprops.content.slop draft.txt     # prints each hit with its line; exit 1 if any
"""
from __future__ import annotations

import re
import sys

PATTERNS = [
    (r"\b\d+-\d+(?:-\d+)?, (?:a|an|the) \w+", "record + tacked-on label ('2-2, a split'): say it as a sentence"),
    (r", (?:a|an) (?:\w+ ){0,2}\w+[.!](?=\s|$)", "label tacked onto the end of a sentence (', a split.'): rewrite"),
    (r", (?:a|an) (?:different|separate|whole|better|cleaner|safer|smarter|tougher|bigger|riskier) "
     r"(?:bet|play|story|number|question|animal|spot|price|look)\b",
     "appositive verdict (', a different bet'): fold it into the sentence or cut it"),
    (r"\bwhich is (?:the|what) (?:thing|key|part|one|bit)\b", "'which is the thing to watch' filler"),
    (r"\bthe (?:thing|key|part|one) to (?:watch|know|remember|note)\b", "'the thing to watch' filler"),
    (r"(?:^|[.!?]\s+)So,? (?:this|that|it|here)\b", "'So this is…' opener"),
    (r"\bworth (?:noting|mentioning|flagging|pointing out)\b", "'worth noting'"),
    (r"\b(?:that said|here'?s the thing|here'?s (?:why|what)|to be clear|make no mistake|let'?s be honest|"
     r"bottom line|in short|all in all|at the end of the day|the upshot)\b", "stock transition"),
    (r"\bit'?s not (?:just )?(?:a |an |about )?\w+[^.!?\n]{0,40}[,;] it'?s\b", "'it's not X, it's Y'"),
    (r"\bThe (?:catch|kicker|tell|rub|case|angle|read|story|takeaway)(?: here)?:", "colon reveal ('The catch:')"),
    (r"\b(?:the|a) (?:real|bigger) (?:story|question|edge|tell)\b", "'the real story'"),
    (r"\b(?:crucially|notably|importantly|ultimately|essentially|interestingly)\b", "AI adverb"),
    (r"\b(?:delve|tapestry|landscape|testament|underscores?|navigat(?:e|ing)|leverag(?:e|ing)|robust|nuanced|"
     r"seamless(?:ly)?|pivotal|myriad)\b", "AI vocabulary"),
    (r"\bhonest(?:ly)? about (?:the )?(?:risk|downside)\b", "announcing honesty"),
    (r"\bnone of (?:that|this) (?:is|means)\b", "'none of that is…'"),
    (r"[—–]", "em/en dash: use a comma, period or parentheses"),
    # found in our own 10-31 posts
    (r"\b(?:that|this) is the (?:honest|key|important|tricky|interesting|scary|fun) part\b", "'that is the honest part'"),
    (r"(?:^|[.!?]\s+)(?:The (?:play|risk|danger|worry|concern|move|good news|bad news|plan|verdict)|Slate note|"
     r"Bottom line|Verdict)\s*:", "label + colon set-up ('The play:', 'Slate note:')"),
    (r"\b(?:price|value|volume|minutes|the edge|the market) is where\b", "'X is where…' stock sentence"),
    (r"\bmatters here\b|\bin a good way\b", "'matters here' / 'in a good way' filler"),
    (r"\bneither [^.!?\n]{0,60}, but neither\b", "symmetric 'neither…, but neither…'"),
    (r", not (?:a |an |the )?(?:\w+ ){0,2}\w+[.!](?=\s|$)", "contrast tail (', not a streak.'): rewrite"),
    (r"\b(?:it is|that is|there is|he is|he has|she is|they are|we are|you are|is not|are not|does not|do not|did not|"
     r"was not|cannot|will not|would not|has not|have not)\b", "no contraction: write it's / he's / doesn't…"),
]
_RX = [(re.compile(p, re.IGNORECASE), why) for p, why in PATTERNS]


def hits(text: str | None) -> list[tuple[str, str]]:
    """(matched text, why) for every tell in the text."""
    if not isinstance(text, str):
        return []
    return [(m.group(0).strip(" .!?"), why) for rx, why in _RX for m in rx.finditer(text)]


def fix(text: str) -> str:
    """Mechanical fixes only: em/en dashes between words become commas; number ranges keep a hyphen."""
    t = re.sub(r"(\d)\s*[–—]\s*(\d)", r"\1-\2", text)
    t = re.sub(r"\s*[—–]\s*", ", ", t)
    return re.sub(r",\s*,", ",", t)


def main(argv: list[str] | None = None) -> int:
    paths = (argv if argv is not None else sys.argv[1:]) or ["-"]
    n = 0
    for p in paths:
        text = sys.stdin.read() if p == "-" else open(p, encoding="utf-8").read()
        for i, line in enumerate(text.splitlines(), 1):
            for m, why in hits(line):
                n += 1
                print(f"{p}:{i}: \"{m}\" -> {why}\n    {line.strip()[:160]}")
    print(f"{n} AI-isms found" if n else "clean")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
