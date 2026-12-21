"""Evaluate archived auto-generated chapter questions, controlling output position and granularity."""
import argparse
import re
import time
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest,file_digest
from sv_joint_visible.replay import save
from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api

from . import story_span_plan as prior

span = prior.job
ctx, base, CODE = span.ctx, span.base, span.CODE
ROOT = ctx.ROOT.parent/"story_topic"
PROTOCOL = Path(__file__).with_name("story_topic_1221.md")
JOBS = {"auto_short":("auto","old"), "auto":("auto","old"),
        "auto_reverse":("auto","reversed"), "manual_reverse":("manual","reversed")}


def raw_chapters(text):
    pairs = re.findall(r"^([123])\.\s+([^\n]+)$",text,re.MULTILINE)
    if [p[0] for p in pairs]!=["1","2","3"]:
        raise ValueError("Unclear chapter order")
    return [s.strip() for _,s in pairs]


def request(row, prompt):
    images = row["frames"]
    state=span.scope.quote.state(prompt["goal"],row["words"],images,"marked")
    return state, images, prompt["questions"]


def prepare():
    ctx.check_resource()
    cache=Cache(False)
    old, full=span.locked()
    prior.frozen()
    src, obs, _, _=ctx.prepare(CODE)
    media=ctx.pilot.inputs(CODE)[0]
    brief=(media.parent.parent.parent/"instruction.md").read_text().strip()
    if src["goals"]["direct"]!=brief:
        raise ValueError("Different raw input")
    options=full["records"]
    small=[dict(words=z["asr"],frames=z["frames"]) for z in obs]
    prompts,specs,hashes={},{},{}
    for kind,origin in base.choice.ORIGINS.items():
        cfg=read(origin/CODE/"inputs.json")
        original=read(origin/CODE/"scores.json")["rows"]
        base.story_position.check_original(cache,obs,cfg,original)
        if kind=="auto" and not cfg.get("generation"):
            raise ValueError("No automatic question history")
        specs[kind]={name:(None,answers) for name,answers in original[0]["scores"].items()}
        hashes[kind]=digest(cfg)
        prompts[kind]=cfg
    jobs={}
    keys={}
    for name,(source,order) in JOBS.items():
        question=base.story_position.arrange(prompts[source]["questions"],list(specs[source]),order)
        jobs[name]=dict(goal=prompts[source]["goal"],questions=question)
        records=small if name=="auto_short" else options
        keys[name]=[api.request_key(cache.tag,*request(row,jobs[name])) for row in records]
    for i,row in enumerate(options):
        expected=api.request_key(cache.tag,*request(row,prompts["manual"]))
        if expected!=old["runs"]["manual"]["rows"][i]["key"]:
            raise ValueError("Control question changed")
        if row["first"]==row["last"] and keys["auto_short"][row["first"]]!=keys["auto"][i]:
            raise ValueError("Single caption changed")
    n=len(set(k for group in keys.values() for k in group))
    if n>779:
        raise ValueError("Request budget")
    seal=dict(inputs=digest(full),sources=hashes,original=digest(src),prompts=jobs,requests=keys,
              chapters=raw_chapters(brief),model=cache.model,implementation=file_digest(__file__),
              protocol=file_digest(PROTOCOL))
    save(ROOT/"inputs.json",seal)
    print("requests",sum(map(len,keys.values())),"unique",n,flush=True)
    return seal,small,options,specs


def collect(mode):
    seal,small,options,specs=prepare()
    if mode=="prepare":
        return
    if mode=="measure":
        ctx.check_resource()
        ctx.verify_device()
    cache=Cache(mode=="measure")
    runs={}
    last=0.
    for job, keys in seal["requests"].items():
        spec=specs[JOBS[job][0]]
        records=small if job=="auto_short" else options
        out,costs=[],[]
        for i,(key,row) in enumerate(zip(keys,records,strict=True)):
            ctx.check_time()
            if time.monotonic()-last > 6:
                ctx.check_resource()
                last=time.monotonic()
            args=request(row,seal["prompts"][job])
            ans,stamp=api.call(cache,*args)
            if stamp["key"]!=key or list(ans)!=list(args[-1]):
                raise ValueError("Changed question order")
            out.append(dict(index=i,scores=ctx.pilot.combine(ans,spec),key=key))
            costs.append(stamp)
            if i%50==0:
                print(job,i+1,"of",len(keys),"new",cache.added,flush=True)
        runs[job]=dict(rows=out,cost=trace_summary(costs))
        save(ROOT/(job+".json"),dict(response=runs[job],inputs=digest(seal)))
    if cache.added>779 or mode=="replay" and cache.added:
        raise ValueError("Unexpected requests")
    save(ROOT/"answers.json",dict(runs=runs,inputs=digest(seal)))
    print("new",cache.added,flush=True)


def locked():
    seal=read(ROOT/"inputs.json")
    session=read(ROOT/"answers.json")
    if (session["inputs"]!=digest(seal) or seal["inputs"]!=digest(span.locked()[1])
        or seal["implementation"]!=file_digest(__file__) or seal["protocol"]!=file_digest(PROTOCOL)):
        raise ValueError("Modified protocol")
    for label in JOBS:
        run=session["runs"][label]
        proof=read(ROOT/(label+".json"))
        if proof!=dict(response=run,inputs=digest(seal)) or [x["key"] for x in run["rows"]]!=seal["requests"][label]:
            raise ValueError("Modified answers")
    return session["runs"],seal


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=["prepare","measure","replay"])
    mode=p.parse_args().mode
    collect(mode)
    if mode!="prepare":
        locked()
