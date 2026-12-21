"""Freeze P05 chapter ablations. Lexical controls use the original task text, never the local answer checks."""
import math
import re
from collections import Counter
from statistics import fmean

from highlightjev.campaign import read
from highlightjev.contracts import digest,file_digest
from sv_joint_visible.replay import save
from . import story_topic as job

prior, CODE = job.prior, job.CODE
base, ctx = job.base, job.ctx
ROOT = job.ROOT
METHODS = ("small", "ranked", "auto", "pooled", "left", "right",
           "manual", "direct", "auto_reverse", "manual_reverse",
           "auto_both", "manual_both", "word", "char")


def terms(text, unit):
    words = re.findall("[a-z0-9]+",text.lower())
    if unit=="word":
        return Counter(words)
    if unit!="char":
        raise ValueError("Unknown features")
    line=" ".join(words)
    return Counter(line[i:i+3] for i in range(len(line)-2))


def cosine(docs, questions, unit):
    if not docs:
        raise ValueError("No documents")
    counts=[terms(s,unit) for s in docs]
    df=Counter(t for doc in counts for t in doc)

    def normed(row):
        vector={k:f*(1+math.log((1+len(docs))/(1+df[k]))) for k,f in row.items()}
        length=math.sqrt(math.fsum(x*x for x in vector.values())) or 1.
        return {k:x/length for k,x in vector.items()}

    vectors=[normed(x) for x in counts]
    result=[]
    for question in questions:
        q=normed(terms(question,unit))
        result.append([math.fsum(x*d.get(t,0) for t,x in q.items()) for d in vectors])
    return result


def mean_answer(left, right):
    if set(left)!=set(right):
        raise ValueError("Topic mismatch")
    return {k:[(a+b)/2 for a,b in zip(v,right[k],strict=True)] for k,v in left.items()}


def channels(runs, meta, controls, old, options):
    pool=[(v["first"],v["last"]) for v in options]
    small=base.signals(CODE,runs["auto_short"]["rows"])
    curves=prior.average_pool(base.role_curves(CODE,small),pool)
    m=dict(small=curves,ranked=[base.ranks(r) for r in curves])
    direct=controls["scores"]["direct"]
    a={}
    for key in ("manual","auto","auto_reverse","manual_reverse"):
        rs=(old["manual"] if key=="manual" else runs[key])["rows"]
        a[key]=base.signals(CODE,rs)
        m[key]=base.role_curves(CODE,a[key])
    if m["manual"]!=controls["scores"]["answer"]:
        raise ValueError("Changed manual control")
    for k in ("manual","auto"):
        m[k+"_both"]=base.role_curves(CODE,mean_answer(a[k],a[k+"_reverse"]))
    m["pooled"]=[base.ranks([fmean(x) for x in zip(*a["auto"].values(),strict=True)])]*6
    m["left"]=m["auto"][2:]+m["auto"][:2]
    m["right"]=m["auto"][-2:]+m["auto"][:-2]
    m["direct"]=direct
    for k in ("word","char"):
        lines=cosine([z["words"]["inside"] for z in options],meta["chapters"],k)
        m[k]=[base.ranks(r) for r in lines for _ in range(2)]
    if set(m)!=set(METHODS):
        raise ValueError("Incomplete score grid")
    return {k:m[k] for k in METHODS}


def fingerprint():
    return dict(inputs=file_digest(ROOT/"inputs.json"),answers=file_digest(ROOT/"answers.json"),
                source=file_digest(prior.job.ROOT/"lock.json"),logic=file_digest(__file__),
                protocol=file_digest(job.PROTOCOL))


def freeze():
    ctx.check_resource()
    runs, meta=job.locked()
    controls=prior.frozen()
    old, dataset=job.span.locked()
    options=dataset["records"]
    for k,row in enumerate(options):
        i=row["first"]
        if row["last"]==i and runs["auto"]["rows"][k]["scores"]!=runs["auto_short"]["rows"][i]["scores"]:
            raise ValueError("Changed original answer")
    src=read(ctx.ROOT/CODE/"inputs.json")["rows"]
    rows=[dict(**r,initial=src[r["first"]]["quoted"]["short"]["inside"].strip()[0]) for r in options]
    scores=channels(runs,meta,controls,old["runs"],options)
    timelines={}
    for n in prior.BUDGETS:
        ctx.check_resource()
        table={}
        for rule,line in scores.items():
            edit,trace=prior.choose(n,rows,line)
            table[rule]=dict(plan=edit,trace=trace)
        for old_key,new_key in (("answer","manual"),("direct","direct")):
            if controls["timelines"][str(n)][old_key]!=table[new_key]:
                raise ValueError("Changed controls")
        timelines[str(n)]=table
        print(n,"unique",len({digest(x["plan"]) for x in table.values()}),flush=True)
    data=dict(timelines=timelines,scores=scores)
    save(ROOT/"plans.json",data)
    save(ROOT/"lock.json",dict(seal=digest(data),inputs=fingerprint()))


def frozen():
    job.locked()
    prior.frozen()
    data=read(ROOT/"plans.json")
    if read(ROOT/"lock.json")!=dict(seal=digest(data),inputs=fingerprint()):
        raise ValueError("Changed plans")
    return data


if __name__=="__main__":
    freeze()
    frozen()
