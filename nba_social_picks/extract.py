"""Pull a prediction out of free text: which side, spread or moneyline, total lean, projected score.

Social posts are messy, so every field is optional. A post counts as relevant only if it
names one of the two teams AND contains betting / prediction language or a score.
"""
import re
from dataclasses import dataclass, field, asdict

from teams import aliases

PICK_WORDS = re.compile(
    r"\b(pick|picks|bet|betting|lean|leaning|lock|play|tail|fade|spread|ats|ml|moneyline|"
    r"over|under|o/u|total|prediction|predict|projected|units?|\dU|best bet|potd|cover)\b",
    re.I,
)
NUM = r"(\d{1,2}(?:\.5)?)(?![\d.])"  # never the first digits of odds like +186


def _alias_pattern(code: str) -> re.Pattern:
    parts = []
    for a in aliases(code):
        esc = re.escape(a)
        # 3-letter codes like DEN / WAS / MIN only count in capitals, to avoid ordinary words
        if len(a) <= 3 and a.isupper():
            parts.append(f"(?-i:\\b(?:{esc}|{re.escape(a.title())})\\b)")  # DEN or Den, never 'den'
        else:
            parts.append(f"\\b{esc}\\b")
    return re.compile("(?i:" + "|".join(parts) + ")")


@dataclass
class Prediction:
    relevant: bool = False
    side: str | None = None          # team code picked to win or cover
    market: str | None = None        # "spread" | "moneyline"
    line: float | None = None        # e.g. -6.5 / +7.5
    total_lean: str | None = None    # "Over" | "Under"
    total_line: float | None = None
    score: str | None = None         # e.g. "DEN 117-112 PHI"
    notes: list[str] = field(default_factory=list)

    def as_dict(self):
        d = asdict(self)
        d["notes"] = "; ".join(self.notes)
        return d


def extract(text: str, away: str, home: str) -> Prediction:
    p = Prediction()
    if not text:
        return p
    pats = {away: _alias_pattern(away), home: _alias_pattern(home)}
    mentioned = [c for c, pat in pats.items() if pat.search(text)]
    if not mentioned:
        return p

    # Side + spread / moneyline: "Nuggets -6.5", "Sixers +7.5", "76ers ML", "Denver to win"
    side_hits = []
    for code, pat in pats.items():
        for m in pat.finditer(text):
            tail = text[m.end(): m.end() + 25]
            s = re.match(r"\s*\(?\s*([+-])\s*" + NUM, tail)
            if s:
                side_hits.append((m.start(), code, "spread", float(s.group(1) + s.group(2))))
                continue
            if re.match(r"\s*(ml\b|moneyline\b|to win\b|straight up\b|su\b|win\b)", tail, re.I):
                side_hits.append((m.start(), code, "moneyline", None))
                continue
            if re.match(r"\s*(to cover|cover)\b", tail, re.I):
                side_hits.append((m.start(), code, "spread", None))
    # Phrases that put the verb first: "take Denver", "back the Sixers", "fade the Nuggets"
    for code, pat in pats.items():
        for m in re.finditer(r"\b(take|taking|back|backing|like|love|hammer|riding)\s+(the\s+)?", text, re.I):
            if pat.match(text, m.end()):
                side_hits.append((m.start(), code, p.market or "moneyline", None))
        for m in re.finditer(r"\bfade\s+(the\s+)?", text, re.I):
            if pat.match(text, m.end()):
                other = home if code == away else away
                side_hits.append((m.start(), other, "spread", None))
                p.notes.append(f"fading {code}")

    if side_hits:
        picked = {h[1] for h in side_hits}
        if len(picked) > 1:
            p.notes.append("mentions picks on both teams")
        # prefer the most specific hit (one with a line), then the earliest
        _, p.side, p.market, p.line = sorted(side_hits, key=lambda h: (h[3] is None, h[0]))[0]

    # Total: "Over 227.5", "u226.5", "O 227"
    t = re.search(r"\b(over|under|o|u)\s?(\d{3}(?:\.5)?)\b", text, re.I)
    if t:
        p.total_lean = "Over" if t.group(1).lower().startswith("o") else "Under"
        p.total_line = float(t.group(2))
    elif re.search(r"\b(the over|over is the play|hammer the over)\b", text, re.I):
        p.total_lean = "Over"
    elif re.search(r"\b(the under|under is the play|hammer the under)\b", text, re.I):
        p.total_lean = "Under"

    # Score: "Nuggets 117, 76ers 112" / "117-112 Denver" / "DEN 116-111"
    for m in re.finditer(r"(\d{2,3})\s*[-–,:]\s*(\d{2,3})", text):
        a, b = int(m.group(1)), int(m.group(2))
        before = text[max(0, m.start() - 35): m.start()].lower()
        if re.search(r"\b(lost|fell|beat|won|defeated|loss|win over|victory|routed|topped)\b", before):
            continue  # a past result, not a prediction
        if re.match(r"\s*(loss|win|victory|defeat|road loss|home loss)\b", text[m.end(): m.end() + 15], re.I):
            continue
        if 80 <= a <= 160 and 80 <= b <= 160:
            window = text[max(0, m.start() - 40): m.end() + 40]
            first = None
            for code, pat in pats.items():
                mm = pat.search(window)
                if mm and (first is None or mm.start() < first[0]):
                    first = (mm.start(), code)
            if first:
                winner = first[1]
                loser = home if winner == away else away
                p.score = f"{winner} {max(a, b)}-{min(a, b)} {loser}" if a >= b else f"{loser} {b}-{a} {winner}"
            else:
                p.score = f"{a}-{b}"
            break
    if not p.score:
        two = re.findall(r"(" + "|".join(a for c in (away, home) for a in map(re.escape, aliases(c))) + r")\s+(\d{2,3})\b", text, re.I)
        nums = []
        for n, s in two:
            if 80 <= int(s) <= 160:
                code = away if pats[away].fullmatch(n) else home
                nums.append((code, int(s)))
        if len(nums) >= 2 and nums[0][0] != nums[1][0]:
            (c1, s1), (c2, s2) = sorted(nums[:2], key=lambda x: -x[1])
            p.score = f"{c1} {s1}-{s2} {c2}"

    p.relevant = bool(PICK_WORDS.search(text) or p.side or p.total_lean or p.score)
    return p
