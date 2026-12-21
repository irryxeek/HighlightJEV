"""Compare published HTML cells against locked P01, P05 and P08 local development records."""

from pathlib import Path

from lxml import html

from highlightjev.campaign import read

from . import p01_restart as ball
from . import story_ending as ending
from . import story_keep_eval as keep
from . import story_quote as quote
from . import story_scope_eval as scope
from . import story_topic as topic

DESIGN = Path(__file__).resolve().parents[2] / "docs" / "HighlightJEV_design_2026-12-20.html"


def columns(doc, key):
    (node,) = doc.xpath(f'//*[@id="{key}-data"]//table')
    heads = [x.text_content() for x in node.xpath("./thead/tr/th")]
    rows = []
    for row in node.xpath("./tbody/tr"):
        cells = row.xpath("./td")
        if [x.get("data-label") for x in cells] != heads:
            raise ValueError("Mobile label mismatch")
        rows.append([cell.text_content() for cell in cells[1:]])
    return rows


def verify(doc):
    old = read(ball.eq.ROOT / "comparison.json")
    shots = read(ball.ROOT / "comparison.json")
    expected = []
    for arm in ("three", "result_core", "result_trail", "result_away", "restart_trail"):
        data = (old if arm == "three" else shots)["systems"]
        expected.append(
            [str(len(data[f"manual_{arm}_{n}"]["scores"]["strict"]["passed"])) + " 球" for n in (8, 17)]
        )
    if columns(doc, "aftershot") != expected:
        raise ValueError("Basketball score mismatch")
    rows = []
    for c in ("P05", "P08"):
        rec = read(quote.ROOT / c / "review.json")["results"]
        cells = []
        for method in ("original", "marked"):
            key = rec[method]["classes"]["context"]
            cells.append(str(key["calls"]["yes"]) + " / " + str(key["n"]))
        rows.append(cells)
    for c, total in (("P05", 24), ("P08", 9)):
        scores = read(scope.DEST / c / "comparison.json")["methods"]["manual"]["scores"]
        rows.append([f"{scores[x][2][0]} / {total}" for x in ("short", "brief")])
    if columns(doc, "speech") != rows:
        raise ValueError("Dialogue score mismatch")
    film = read(ending.ROOT / "P08" / "comparison.json")["results"]
    full_text = {"已故的答复": "琴师已故的答复"}
    outcomes = []
    for label in ending.POLICIES:
        x = film["brief_" + label]
        if x["legal"] != 46:
            raise ValueError("Incorrect number of options")
        outcomes.append(
            [str(x["which"]), "、".join(full_text.get(s, s) for s in x["plot"]) or "未保留核对对白"]
        )
    if columns(doc, "ending") != outcomes:
        raise ValueError(f"Film evidence mismatch {outcomes}")
    interview = read(topic.ROOT / "P05" / "comparison.json")["results"]
    strategies = ("direct", "word", "manual", "small", "auto", "auto_reverse")
    chapters = [[str(v) for v in interview[k]["chapter"]["counts"][1:]] for k in strategies]
    if columns(doc, "chapters") != chapters:
        raise ValueError("Chapter metrics mismatch")
    outcomes = []
    restrictions = read(keep.FOLDER / "comparison.json")["timeline"]["brief"]["240"]
    for label in ("exact", "protected", "slack", "stable"):
        row = restrictions["jev_" + label]
        if row["which"] != 166 or not row["final_clip"]:
            raise ValueError("Changed ending")
        text = "、".join(full_text.get(s, s) for s in row["plot"])
        outcomes.append([f"{row['overlap']['seconds']:.2f} 秒", text])
    if columns(doc, "keep") != outcomes:
        raise ValueError("Film retention mismatch")
    base = ball.ROOT.parent
    short = read(base / "shortlist/comparison.json")["stats"]
    entries = [short[k + "_outcome_17"] for k in ("all", "generic", "auto_single", "auto")]
    if columns(doc, "shortlist") != [
        [f"{len(r['phases'])} 球", f"{len(r['passed'])} 球", f"{r['score']:.2f}"] for r in entries
    ]:
        raise ValueError("P01 shortlist results changed")
    natural = read(base / "release/comparison.json")["stats"]
    entries = [natural[k] for k in ("manual_confirm", "manual_complete")]
    if columns(doc, "release") != [
        [f"{r['seconds']:g} 秒", f"{r['continuous']} 球", f"{r['focus'] * 100:.2f}%", f"{r['score']:.2f}"]
        for r in entries
    ]:
        raise ValueError("Natural duration results changed")
    trial = read(base / "story_duel/comparison.json")
    names = read(base / "story_name/comparison.json")
    name_plan = read(base / "story_name/plans.json")
    origin = trial["summaries"]["330"]
    contenders = ["single", "joint", "both"]
    table = [[origin["outcomes"][k]["right"], *trial["summary"][k]["330"]] for k in contenders]
    both = names["summary"]["balanced"]
    table.append([both["comparisons"]["right"], *both["counts"]])
    if columns(doc, "duel") != [[str(v) for v in line] for line in table]:
        raise ValueError("P05 playback comparisons no longer match")
    marks = name_plan["stats"]["positions"]
    if (marks["play_last"], marks["label_B"], origin["n"], origin["outcomes"]["both"]["equal"]) != (
        108,
        1,
        187,
        88,
    ):
        raise ValueError("Different P05 order preference")
    if names["summary"]["AB"]["edit"] != both["edit"]:
        raise ValueError("A new movie was selected")
    print("78 data cells and mobile column headers verified")


if __name__ == "__main__":
    verify(html.fromstring(DESIGN.read_text()))
