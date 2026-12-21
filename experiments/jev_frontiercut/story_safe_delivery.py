"""A run name is not an asset identifier. Reuse only the exact playback and card signature."""
import re
from pathlib import Path

from highlightjev.campaign import read
from sv_joint_visible.replay import save
from . import story_link_plan as link
from . import p05_edit
from .story_context import check_resource


def interview(source, folder, plans, index):
    candidates = read(index / "plans.json")["plans"]
    media = read(index / "movies.json")
    if set(candidates) != set(media) or any(link.physical(v) != k for k,v in candidates.items()):
        raise ValueError("Unverified reuse index")
    seen, receipts = {}, {}
    for name, edit in plans.items():
        check_resource()
        if not re.fullmatch("[a-z0-9_]+",name):
            raise ValueError("Invalid run name")
        key=link.physical(edit)
        owner=seen.setdefault(key,name)
        if name != owner:
            receipts[name]=receipts[owner]
            continue
        if key in candidates:
            path=Path(media[key]["path"])
            if not path.is_file() or not path.with_suffix(".mp4.json").is_file():
                raise FileNotFoundError(path)
            saved=p05_edit.export(source,candidates[key],path)
            if media[key]["sha256"] != saved["output_sha256"]:
                raise ValueError("Changed archived media")
        else:
            path=folder/"movies"/name/"submission/result.mp4"
            saved=p05_edit.export(source,edit,path)
        receipts[name]=dict(owner=owner,path=str(path),duration=saved["duration"],sha256=saved["output_sha256"])
        print("verified",name,saved["duration"],flush=True)
    save(folder/"movies.json",receipts)
