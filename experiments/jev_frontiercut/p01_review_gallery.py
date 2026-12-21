"""Show the actual local evidence behind the 65 playback decisions. No model requests."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_remove_eval as ev
from .p01_restart_view import emit
from .story_watch import DEST, check_time, thumbnail

OUT = DEST / "p01_review_gallery.html"
ROOT = ev.ROOT
BASE = ROOT.parent


def reel(rec):
    uri = urlsplit(rec["uri"])
    if uri.scheme != "file" or uri.netloc:
        raise ValueError("Expected local media")
    video = Path(unquote(uri.path)).resolve()
    if not video.is_relative_to(BASE) or file_digest(video) != rec["video_sha256"]:
        raise ValueError("Changed reel")
    return {"url": video.as_uri(), "seconds": rec["seconds"]}


def checked_thumb(frame):
    if file_digest(frame["path"]) != frame["sha256"]:
        raise ValueError("Changed observation")
    return thumbnail(frame)


def build_data():
    check_time()
    meta, plan = ev.plan.locked()
    audit = read(ROOT / "comparison.json")
    events = read(ev.before.audit.audit.BASE / "reference/strict.json")
    refs = {e["id"]: e for e in events["events"]}
    original = read(BASE / "playback/answers.json")["both"]
    remove = read(ROOT / "answers.json")["answers"]
    q = read(ROOT / "inputs.json")["questions"]
    prior = read(BASE / "playback/comparison.json")
    initial = read(BASE / "release/comparison.json")
    if not (
        digest(events) == audit["reference"] == prior["reference"] == initial["reference"]
        and digest(plan) == audit["plan"]
        and digest(prior) == audit["control"]
    ):
        raise ValueError("Different study")
    reels = {}
    for seed in meta["piles"]:
        reels[seed] = [
            reel(initial["systems"][seed + "_complete"]),
            reel(prior["systems"][seed + "_ready"]),
            reel(audit["by_seed"][seed]["movie"]),
        ]
    clips = []
    frames = {}
    for key, row in sorted(meta["table"].items(), key=lambda x: (x[1]["start"], x[1]["end"])):
        refs_in_cut = ev.before.covers([(row["start"], row["end"])], events["events"])
        ps = [original["ready"]["rows"][key]["p"], remove[key]["p"], original["present"]["rows"][key]["p"]]
        rule = plan["rule"][key]
        if refs_in_cut != audit["matched"][key] or rule != ev.plan.reconcile(*ps[:2]):
            raise ValueError("Different record for " + key)
        pics = []
        for f in row["frames"]:
            if not row["start"] <= f["pts"] < row["end"] or (pics and pics[-1][0] >= f["pts"]):
                raise ValueError("Frame outside actual presentation order")
            frames[f["sha256"]] = f
            pics.append((f["pts"], f["sha256"]))
        clips.append(
            dict(
                id=key,
                start=row["start"],
                end=row["end"],
                words=row["inside"],
                pics=pics,
                groups=[s for s, keys in meta["piles"].items() if key in keys],
                events=[refs[i] for i in refs_in_cut],
                scores=ps + [rule["combined"]],
                state=rule["slots"],
                kept=rule["decision"]["mean"],
            )
        )
    with ThreadPoolExecutor(max_workers=4) as threads:
        pictures = dict(zip(frames, threads.map(checked_thumb, frames.values()), strict=True))
    check_time()
    return dict(
        clips=clips,
        reels=reels,
        pictures=pictures,
        questions=[
            meta["questions"]["ready"]["choice0"],
            q["choice0"],
            meta["questions"]["present"]["choice0"],
        ],
    )


if __name__ == "__main__":
    data = build_data()
    print(len(data["clips"]), len(data["pictures"]))
    emit(Path(__file__).with_suffix(".html"), OUT, data)
