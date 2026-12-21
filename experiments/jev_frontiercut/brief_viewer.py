"""Build the private, offline A/B viewer for the three FrontierCutBench development tasks."""

import math
import os
from html import escape
from itertools import pairwise
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from highlightjev.campaign import read
from highlightjev.contracts import file_digest

from . import pilot, pilot_review

ROOT = pilot.ROOT.parent / "jev_frontiercut_brief_v1"
TITLES = {"P01": "篮下进球", "P05": "口述史访谈", "P08": "电影摘要"}
SIDES = {"A": "人工设问", "B": "Qwen 填槽"}


def stamp(seconds):
    minutes, rest = divmod(round(seconds * 100), 6000)
    return f"{minutes:02d}:{rest / 100:05.2f}"


def load_cut(folder, output):
    """Keep the prompts available while the plan or its export is pending."""
    inputs = folder / "inputs.json"
    movie = folder / "submission/result.mp4"
    sidecar = movie.with_suffix(".mp4.json")
    plan_path = folder / "plan.json"
    item = dict(inputs=read(inputs) if inputs.is_file() else {}, intervals=[])
    if not item["inputs"] or not all(p.is_file() and p.stat().st_size for p in (plan_path, movie, sidecar)):
        return item
    plan = read(plan_path).get("plan") or {}
    if not plan.get("cuts"):
        return item
    track = read(sidecar)
    if (
        track.get("plan", {}).get("cuts", track.get("cuts")) != plan["cuts"]
        or track.get("plan", {}).get("chapters") != plan.get("chapters")
        or track.get("plan", {}).get("card_seconds") != plan.get("card_seconds")
        or item["inputs"]["meta"]["source"] != track["source_sha256"]
        or not track["decoded"]
        or not math.isfinite(track["duration"])
        or file_digest(movie) != track["output_sha256"]
    ):
        raise ValueError(f"Inconsistent export in {folder.name}")
    points = pilot_review.timeline(track)
    chapters = plan.get("chapters")
    # Each title card has its own seek point but no corresponding source interval.
    rows = [row for chapter in chapters for row in [None, *chapter["cuts"]]] if chapters else plan["cuts"]
    if [row for row in rows if row is not None] != plan["cuts"]:
        raise ValueError("Chapter order disagrees with the cut list")
    for point, row in zip(points, rows, strict=True):
        if row is not None:
            a, b = row
            item["intervals"].append((a, b, point["t"]))
            point["label"] = f"原片 {stamp(a)} – {stamp(b)}"
        else:
            point["label"] = "题卡 · " + point["label"]
    return dict(
        **item,
        url=quote(os.path.relpath(movie, output)),
        duration=track["duration"],
        points=points,
        source=track["source_sha256"],
    )


def differences(first, second):
    """Partition the union on the source clock, mapping each span back to both playback clocks."""
    boundaries = sorted({v for cuts in (first, second) for a, b, _ in cuts for v in (a, b)})
    groups = {"AB": [], "A": [], "B": []}
    for start, end in pairwise(boundaries):
        offsets = {}
        for side, cuts in (("A", first), ("B", second)):
            for a, b, t in cuts:
                if a <= start < b:
                    offsets[side] = round(t + start - a, 4)
                    break
        if offsets:
            groups["".join(offsets)].append((start, end, offsets))
    return groups


def comparison(old, new):
    if not old["intervals"] or not new["intervals"]:
        return '<p class="pending">两版均成片后可对照原片选段。</p>'
    if old["source"] != new["source"]:
        raise ValueError("Cannot compare cuts from different source videos")
    groups = differences(old["intervals"], new["intervals"])
    totals = {key: math.fsum(b - a for a, b, _ in rows) for key, rows in groups.items()}
    union = sum(totals.values())
    bars = []
    details = []
    for key, label in (("AB", "两版共用"), ("A", "B 删去"), ("B", "B 新增")):
        bars.append(f'<i class="{key}" style="width:{totals[key] / union:.4%}"></i>')
        spans = []
        for a, b, offsets in groups[key]:
            buttons = "".join(
                f'<button data-side="{side}" data-t="{t}">播放 {side}</button>' for side, t in offsets.items()
            )
            spans.append(f'<div class="span"><time>{stamp(a)} – {stamp(b)}</time>{buttons}</div>')
        details.append(f"""<details class="{key}">
            <summary>{label}　{totals[key]:.2f} 秒</summary>
            <div class="scroll">{"".join(spans) or "无对应片段"}</div></details>""")
    return f"""<section class="changes">
        <h3>原片选段重合率　{totals["AB"] / union:.1%}</h3>
        <p>共用时长除以两版选段的并集时长，重复选段只计一次，题卡不计。展开可按原片时间定位。</p>
        <div class="bar">{"".join(bars)}</div><div class="groups">{"".join(details)}</div>
        </section>"""


def questions(inputs):
    if not inputs:
        return "<p>暂无设问记录</p>"
    entries = []
    for i, key in enumerate(inputs["order"]):
        if not key.endswith("0"):
            continue
        q = inputs["questions"][key]
        title = q.get("summary_zh") or inputs.get("questions_zh", {}).get(key[:-1], "")
        options = inputs["options"][i] if inputs.get("options") else q["criteria"]
        choices = "".join(f"<dt>{escape(k)}</dt><dd>{escape(q['criteria'][k])}</dd>" for k in options)
        entries.append(f"""<li><b>{escape(key[:-1])}　{escape(title)}</b>
            <div lang="en">{escape(q["instructions"])}<dl>{choices}</dl></div></li>""")
    summary = f"<p>{escape(inputs['summary_zh'])}</p>" if inputs.get("summary_zh") else ""
    return f"""<details class="questions"><summary>目标与英文设问 · {len(entries)} 题</summary>
        {summary}<p lang="en">{escape(inputs["goal"])}</p>
        <p>按首次排列显示问题和选项，后续轮换省略。</p><ol>{"".join(entries)}</ol></details>"""


def player(side, item):
    heading = f"<h3><b>{side}</b> {SIDES[side]} + Valen</h3>"
    if not item["intervals"]:
        body = '<div class="empty">未成片</div>'
    else:
        url = item["url"]
        points = "".join(
            f'<button data-side="{side}" data-t="{point["t"]}"><time>{stamp(point["t"])}</time>'
            f"<span>{escape(point['label'])}</span></button>"
            for point in item["points"]
        )
        body = f"""<video aria-label="{SIDES[side]}" controls playsinline preload="none" src="{url}"></video>
        <div class="tools"><strong>{stamp(item["duration"])} · {len(item["intervals"])} 段</strong>
          <button data-side="{side}" data-t="0">从头播放</button>
          <a target="_blank" rel="noopener" href="{url}">单独打开 ↗</a></div>
        <div class="timeline scroll">{points}</div>"""
    return f'<section class="cut {side}">{heading}{body}{questions(item["inputs"])}</section>'


def build(original=pilot.ROOT, output=ROOT):
    translations = output / "questions_zh.json"
    summaries = read(translations) if translations.is_file() else {}
    old_translations = original / "questions_zh.json"
    if (output / "manual_questions_zh.json").is_file():
        old_translations = output / "manual_questions_zh.json"
    old_summaries = read(old_translations) if old_translations.is_file() else {}
    notes_path = output / "review_notes.json"
    notes = read(notes_path) if notes_path.is_file() else {}
    tabs, tasks = [], []
    for code, title in TITLES.items():
        old = load_cut(original / code, output)
        new = load_cut(output / code, output)
        for item, labels in ((old, old_summaries), (new, summaries)):
            if item["inputs"] and code in labels:
                item["inputs"]["questions_zh"] = labels[code]
        note = f"<aside>{escape(notes[code])}</aside>" if notes.get(code) else ""
        tabs.append(f'<a href="#{code}">{code}<span>{title}</span></a>')
        tasks.append(f"""<article id="{code}">
            <h2>{title} <small>{code}-0001</small></h2>{note}
            <div class="pair">{player("A", old)}{player("B", new)}</div>
            {comparison(old, new)}</article>""")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    return template.replace("<!--TABS-->", "".join(tabs)).replace("<!--TASKS-->", "".join(tasks))


def write_viewer(original=pilot.ROOT, output=ROOT):
    if original.resolve() == output.resolve():
        raise ValueError("The comparison page must be separate from the pilot viewer")
    doc = build(original, output)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = output / "index.html"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output, delete=False) as file:
        file.write(doc)
    Path(file.name).replace(path)
    return path


if __name__ == "__main__":
    print(write_viewer())
