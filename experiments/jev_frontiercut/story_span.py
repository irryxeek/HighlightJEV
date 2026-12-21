"""P05 whole sound-bite questions. No dialogue witnesses are loaded in this stage."""
import argparse
import time
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from sv_joint_visible.replay import save
from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api

from . import story_scope as scope

ctx = scope.ctx
base = ctx.base
CODE = "P05"
ROOT = ctx.ROOT.parent / "story_span"
PROTOCOL = Path(__file__).with_name("story_span_1221.md")
BRIEF = scope.SCOPES["brief"].ROOT / CODE
FAMILIES = ("manual", "direct")


def sample(bank, left, right):
    if not 0 <= left <= right < len(bank):
        raise ValueError("Bad candidate range")
    data = [x for row in bank[left:right + 1] for x in row["frames"]]
    if len(data) != (right - left + 1) * 8:
        raise ValueError("Unknown input size")
    if not all(a["pts"] < b["pts"] for a, b in zip(data, data[1:])):
        raise ValueError("Input frames must be in order")
    return [data[((2 * i + 1) * len(data)) // 16] for i in range(8)]


def build(src, row, f):
    frames = row["frames"]
    goal = src["goals"][f]
    return scope.quote.state(goal, row["words"], frames, "marked"), frames, src["questions"][f]


def prepare():
    ctx.check_resource()
    source, obs, _, specs = ctx.prepare(CODE)
    pool = base.spans(obs)
    _, d, transcript, meta = ctx.pilot.inputs(CODE)
    if len(pool) != 228 or meta != source["subjects"]:
        raise ValueError("Different source media")
    previous = read(BRIEF / "inputs.json")
    if previous["source"] != digest(source):
        raise ValueError("Source conditions changed")
    records = []
    cache = Cache(False)
    for i, j in pool:
        start, end = obs[i]["start"], obs[j]["end"]
        speech = ctx.contexts(transcript, start, end, d)["quoted"]["short"]
        frames = sample(obs, i, j)
        if any(not start <= x["pts"] < end for x in frames):
            raise ValueError("Frame outside playback")
        records.append(dict(first=i,last=j,start=start,end=end,words=speech,frames=frames))
    requests = {f: [api.request_key(cache.tag, *build(source, r, f)) for r in records] for f in FAMILIES}
    for k, (i,j) in enumerate(pool):
        if i == j and any(requests[f][k] != previous["requests"][f][i] for f in FAMILIES):
            raise ValueError("Different question or input for singleton")
    single = sum(i == j for i,j in pool)
    data = dict(records=records, source=digest(source), requests=requests, singletons=single,
                protocol=file_digest(PROTOCOL), implementation=file_digest(__file__), previous=digest(previous))
    save(ROOT / "inputs.json", data)
    print("eligible",len(pool),"singletons",single,"reusable",2*single,flush=True)
    return data, source, specs


def collect(mode):
    data, src, specs = prepare()
    if mode == "prepare":
        return
    if mode == "measure":
        ctx.check_resource()
        ctx.verify_device()
    cache = Cache(mode=="measure")
    reports = {}
    last = 0.
    for f in FAMILIES:
        rows,costs=[],[]
        for i, row in enumerate(data["records"]):
            ctx.check_time()
            if time.monotonic() - last > 6:
                ctx.check_resource()
                last = time.monotonic()
            args = build(src, row, f)
            answer, cost = api.call(cache, *args)
            if cost["key"] != data["requests"][f][i] or list(answer)!=list(args[2]):
                raise ValueError("Changed input")
            rows.append(dict(index=i, scores=ctx.pilot.combine(answer,specs[f]), key=cost["key"]))
            costs.append(cost)
            if i%40==0:
                print(f,i+1,"of",len(data["records"]),"new",cache.added,flush=True)
        reports[f] = dict(rows=rows,cost=trace_summary(costs))
    if cache.added > 2*(len(data["records"])-data["singletons"]) or mode=="replay" and cache.added:
        raise ValueError("Unexpected inference")
    save(ROOT/"answers.json", dict(runs=reports, inputs=digest(data)))
    print("new",cache.added, flush=True)


def locked():
    records = read(ROOT/"inputs.json")
    data = read(ROOT/"answers.json")
    if (data["inputs"] != digest(records) or file_digest(PROTOCOL) != records["protocol"]
        or file_digest(__file__) != records["implementation"] or records["previous"] != digest(read(BRIEF/"inputs.json"))
        or records["source"] != digest(read(ctx.ROOT / CODE / "inputs.json"))
        or set(data["runs"]) != set(FAMILIES)):
        raise ValueError("Changed evidence")
    for k, r in data["runs"].items():
        if [x["key"] for x in r["rows"]] != records["requests"][k]:
            raise ValueError("Changed candidate order")
    return data, records


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step",choices=("prepare","measure","replay"))
    p=parser.parse_args()
    collect(p.step)
    if p.step!="prepare":
        locked()
