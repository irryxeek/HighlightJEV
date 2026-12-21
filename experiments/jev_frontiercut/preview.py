"""Build a portable, offline review bundle for local engineering exercises only."""

import json
import os
import tempfile
import zipfile
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import briefs, local, render

INFO = {
    "ride": (
        "事件提取",
        "试骑表演",
        "能否把特技动作和采访分开？",
        "原片 155 秒附近有采访转场。六序平均把这一段的入点从 155 秒移到 158 秒。密集动作能否完整看清还要逐个确认。",
    ),
    "interview": (
        "访谈精剪",
        "收养犬访谈",
        "谁在回答，回答保留了什么？",
        "强调说话人后补回 34.21 至 51.07 秒的初见回忆。原问题没有保留在成片开头，回答起句仍依赖前文。",
    ),
    "ceremony": (
        "叙事摘要",
        "毕业仪式",
        "几代人指的是同一组人吗？",
        "先前选了供应商的家族传承。核实关系后改选 178.06 秒起的校友仪式。仍有 14/15 段被判断支持该主题，证据筛选偏宽。",
    ),
}
TITLES = {
    "direct": "通用保留题",
    "structured": "分任务提问",
    "attributed": "核实人物关系",
    "balanced": "六序平均",
}


def export():
    root = local.ROOT
    info = {}
    paths = []
    for case, brief in briefs.BRIEFS.items():
        source = local.DATA / (brief["source"] + ".mp4")
        first = read(local.HERE / (case + "_delivery.json"))
        edits = first["arms"]
        if case == "ride":
            plan = read(local.HERE / "ride_permutation.json")["plans"]["all"]
            edits["balanced"] = dict(cuts=plan["cuts"])
        else:
            edits["attributed"] = read(local.HERE / (case + "_attributed_export.json"))["plan"]
            if (
                edits["attributed"]["cuts"]
                != read(local.HERE / (case + "_permutation.json"))["plans"]["all"]["cuts"]
            ):
                raise ValueError("Six-order decision changed the final cuts")
        group = dict(about=INFO[case], edits=[])
        for arm, p in edits.items():
            rel = Path(case) / arm / "result.mp4"
            movie = root / rel
            movie.parent.mkdir(parents=True, exist_ok=True)
            val = render.render(source, [tuple(i) for i in p["cuts"]], movie)
            if val != p.get("delivery", val) or not val["decoded"] or not val["has_audio"]:
                raise ValueError("Unverified delivery")
            paths.append(rel)
            group["edits"].append(
                dict(
                    title=TITLES[arm],
                    src=rel.as_posix(),
                    duration=val["duration"],
                    cuts=p["cuts"],
                    sha256=val["output_sha256"],
                )
            )
        info[case] = group
    out = root / "index.html"
    text = (local.HERE / "preview.html").read_text().replace("__DATA__", json.dumps(info, ensure_ascii=False))
    if out.exists() and out.read_text() != text:
        raise ValueError("Preview version differs")
    if not out.exists():
        out.write_text(text)
    save(
        local.HERE / "preview.json",
        dict(
            official=False,
            source="TVSum",
            payload=digest(info),
            videos={str(p): file_digest(root / p) for p in paths},
        ),
    )
    bundle = root / "JEV_local_edit_comparison.zip"
    if not bundle.exists():
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            new = Path(tmp) / bundle.name
            with zipfile.ZipFile(new, "w", zipfile.ZIP_STORED) as z:
                for p in [Path("index.html"), *paths]:
                    z.write(root / p, p.as_posix())
            os.link(new, bundle)
    with zipfile.ZipFile(bundle) as z:
        if z.testzip() is not None or z.namelist() != ["index.html", *[p.as_posix() for p in paths]]:
            raise ValueError("Damaged or incomplete bundle")
        for p in z.namelist():
            if z.read(p) != (root / p).read_bytes():
                raise ValueError("Stale file " + p)
    print(out, len(paths), bundle.stat().st_size)


if __name__ == "__main__":
    export()
