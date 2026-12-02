"""Offline checks for the text parser, using the kind of posts seen for Nuggets @ 76ers."""
from extract import extract

CASES = [
    ("Nuggets -6.5 tonight, Sixers on b2b without Embiid. 2U", dict(side="DEN", market="spread", line=-6.5)),
    ("Taking the Sixers +7.5, Maxey goes off", dict(side="PHI", line=7.5)),
    ("POTD: 76ers ML +196 (1u)", dict(side="PHI", market="moneyline")),
    ("Den/Phi over 227.5 is the play", dict(total_lean="Over", total_line=227.5)),
    ("My prediction: Nuggets 117, 76ers 112", dict(score="DEN 117-112 PHI")),
    ("fade the Nuggets tonight, they can't defend", dict(side="PHI")),
    ("Jokic is so good lol watching the Nuggets game", dict(relevant=False)),
    ("Lakers -4 and Celtics ML", dict(relevant=False)),
    ("u226.5 Nuggets Sixers, tired legs", dict(total_lean="Under", total_line=226.5)),
]

fails = 0
for text, want in CASES:
    got = extract(text, "DEN", "PHI").as_dict()
    if "relevant" not in want:
        want["relevant"] = True
    bad = {k: (v, got[k]) for k, v in want.items() if got[k] != v}
    print("OK  " if not bad else "FAIL", text, "" if not bad else bad)
    fails += bool(bad)
print(f"\n{len(CASES) - fails}/{len(CASES)} passed")
