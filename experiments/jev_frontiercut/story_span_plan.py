"""Rank P05 playable candidate answers, verify controls, then seal all 35 timelines."""
import math
from statistics import fmean

from highlightjev.campaign import read
from highlightjev.contracts import digest,file_digest
from sv_joint_visible.replay import save

from . import story_span as job

base, CODE = job.base, job.CODE
TOPICS = tuple(base.p05_edit.TOPICS)
METHODS = ("mean", "ranked", "answer", "pooled", "direct", "left", "right")
BUDGETS = (328,329,330,331,332)
CARDS = 3 * base.p05_edit.CARD_SECONDS


def average_pool(lines, pool):
    if len(lines)!=6 or not pool or len({len(r) for r in lines})!=1:
        raise ValueError("Six ordered score curves required")
    if any(not 0<=i<=j<len(lines[0]) for i,j in pool):
        raise ValueError("Candidate outside source")
    return [[fmean(row[i:j+1]) for i,j in pool] for row in lines]


def channels(rows, old, pool):
    if any(len(r["rows"]) != len(pool) for r in rows.values()):
        raise ValueError("Incomplete interview answers")
    original = average_pool(old,pool)
    features = base.signals(CODE,rows["manual"]["rows"])
    manual = base.role_curves(CODE, features)
    direct = base.ranks([base.choice.value(CODE,r["scores"]["keep"]) for r in rows["direct"]["rows"]])
    pooled = base.ranks([fmean(z) for z in zip(*features.values(),strict=True)])
    return dict(mean=original, ranked=[base.ranks(x) for x in original], answer=manual, pooled=[pooled]*6,
                direct=[direct]*6, left=manual[2:]+manual[:2], right=manual[-2:]+manual[:-2])


def choose(target, rows, scores):
    if len(scores)!=6 or not all(len(r)==len(rows) for r in scores):
        raise ValueError("Missing chapter scores")
    intervals = [[r["start"],r["end"]] for r in rows]
    adjust = [-.25*r["initial"].islower() - .005*abs(r["end"]-r["start"]-53) for r in rows]
    values = [[x+z for x,z in zip(row,adjust,strict=True)] for row in scores]
    picked = base.dp.select(intervals,values,100*(target-CARDS),min_gap=.30,tolerance=40)
    ids = picked["path"]
    idx = [[rows[k]["first"],rows[k]["last"]] for k in ids]
    cuts = [intervals[k] for k in ids]
    chapters = [dict(id=t,title=base.p05_edit.TOPICS[t][0],cuts=cuts[j*2:j*2+2], rows=idx[j*2:j*2+2])
                for j,t in enumerate(TOPICS)]
    secs = round(math.fsum(b-a for a,b in cuts)+CARDS,5)
    if picked["ticks"]!=100*(target-CARDS) or abs(secs-target)>.08:
        raise ValueError("Not duration matched")
    return dict(chapters=chapters,cuts=cuts,seconds=secs,card_seconds=base.p05_edit.CARD_SECONDS), picked


def fingerprint():
    return dict(code=file_digest(__file__),answers=file_digest(job.ROOT/"answers.json"),
                source=file_digest(job.ROOT/"inputs.json"),channels=file_digest(job.BRIEF/"channels.json"),
                dp=file_digest(base.dp.__file__),base=file_digest(base.__file__))


def freeze():
    job.ctx.check_resource()
    answers, data = job.locked()
    originals = job.scope.grid.locked("brief")[CODE]
    old = read(job.BRIEF/"channels.json")["scores"]["manual"]
    records = data["records"]
    pool = [[r["first"],r["last"]] for r in records]
    src = read(job.ctx.ROOT/CODE/"inputs.json")["rows"]
    rows = [dict(**r,initial=src[i]["quoted"]["short"]["inside"].strip()[0])
            for r,(i,_) in zip(records,pool,strict=True)]
    short = read(job.BRIEF/"answers.json")["runs"]
    for k,(i,j) in enumerate(pool):
        if i==j:
            for f in job.FAMILIES:
                if answers["runs"][f]["rows"][k]["scores"]!=short[f]["rows"][i]["scores"]:
                    raise ValueError("Changed original decision")
    scores = channels(answers["runs"],old,pool)
    timelines = {}
    for n in BUDGETS:
        job.ctx.check_resource()
        table = {}
        for rule, curve in scores.items():
            edit,trace=choose(n, rows, curve)
            if rule=="mean":
                expected=originals[str(n)]
                if edit!=expected["plans"]["brief_manual"] or any(
                    expected["logs"]["brief_manual"][k]!=item for k,item in trace.items()
                ):
                    raise ValueError("Failed matched control")
            table[rule]=dict(plan=edit,trace=trace)
        timelines[str(n)] = table
        print(n,"plans",len(table),"unique",len({digest(x["plan"]) for x in table.values()}),flush=True)
    plans=dict(timelines=timelines, scores=scores)
    save(job.ROOT/"plans.json",plans)
    save(job.ROOT/"lock.json",dict(seal=digest(plans),inputs=fingerprint()))


def frozen():
    job.locked()
    plans=read(job.ROOT/"plans.json")
    if read(job.ROOT/"lock.json")!=dict(seal=digest(plans),inputs=fingerprint()):
        raise ValueError("Changed inputs, questions or cuts")
    return plans


if __name__=="__main__":
    freeze()
    frozen()
