"""One local ledger for the eight starters and all forty re-edit decisions."""

import csv
import io
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as task
from . import story_sense_cut as cut
from . import story_sense_decide as make

COLS = (
    "任务",
    "初剪",
    "方案",
    "获准位置数",
    "实际替换位置_从1起",
    "原段秒",
    "备选秒",
    "成片秒",
    "同章例句_49",
    "同章信息_24",
    "完整要点_12",
    "全片信息_24",
    "全片要点_12",
    "电影剧情_9",
    "新增登记",
    "移出登记",
    "文件SHA256",
    "本机路径",
)


def rows(code):
    folder = cut.ROOT / code
    grid, study, receipt, old, summary = map(
        read,
        (
            folder / "plans.json",
            folder / "impact.json",
            folder / "delivery/movies.json",
            task.ROOT / code / "movies.json",
            folder / "delivery/summary.json",
        ),
    )
    if (
        not digest(grid) == read(cut.ROOT / "locked.json")[code] == study["seal"]
        or study["official"]
        or digest(receipt) != summary["manifest"]
    ):
        raise ValueError("Unverified edit")
    keys = task.locked(code)
    rows_by_arm = task.base.sources(code)[0]
    known = {}
    for base in keys["starts"]:
        for m in ("", *make.METHODS):
            tag = base + "_" + m if m else base
            info = (receipt if m else old)[tag]
            if info["path"] not in known:
                known[info["path"]] = file_digest(info["path"])
            if known[info["path"]] != info["sha256"]:
                raise ValueError("Video changed")
            k = grid["changed"].get(tag)
            src = study["groups"][tag]
            change = study["effects"].get(tag, dict(gained=[], lost=[]))
            n = sum(t["decision"] == "alternate" for t in grid["decisions"].get(tag, {}).values())
            at = keys["slots"][k]["index"] + 1 if k else ""
            before = after = ""
            if k:
                slot = keys["slots"][k]
                sources = rows_by_arm[slot["arm"]]
                before, after = [
                    "–".join(f"{s:.2f}" for s in task.interval(sources, slot[label]))
                    for label in ("original", "alternate")
                ]
            values = (
                (*src["chapter"]["counts"], *src["anywhere"]["counts"][1:], "")
                if code == "P05"
                else ("", "", "", "", "", src["count"])
            )
            yield (
                code,
                base,
                m or "initial",
                n if m else "",
                at,
                before,
                after,
                round(info["duration"], 3),
                *values,
                "、".join(change["gained"]),
                "、".join(change["lost"]),
                info["sha256"],
                info["path"],
            )


def main():
    records = [v for c in cut.CODES for v in rows(c)]
    if len(records) != 48 or any(len(v) != len(COLS) for v in records):
        raise ValueError("Incomplete export")
    buf = io.StringIO(newline="")
    csv.writer(buf, delimiter="\t", lineterminator="\n").writerows([COLS, *records])
    path = Path(cut.ROOT) / "versions.tsv"
    content = buf.getvalue().encode("utf-8-sig")
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError("Existing ledger differs")
    else:
        path.write_bytes(content)
    print(path, len(records), "variants", len({x[-2] for x in records}), "unique films", file_digest(path))


if __name__ == "__main__":
    main()
