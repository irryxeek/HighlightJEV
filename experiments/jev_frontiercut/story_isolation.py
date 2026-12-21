"""Change only the native full-attention visibility on pre-verified P05 requests."""
import argparse
import os
import time
from collections import Counter
from pathlib import Path

from sv_jev_direct.run import Cache
from sv_jev_direct.measure import trace_summary
from sv_jev_position import api
from sv_joint_visible.replay import save
from highlightjev.campaign import read
from highlightjev.contracts import digest,file_digest

from . import story_topic_plan as prior

job=prior.job
ctx, CODE = job.ctx, job.CODE
ROOT=ctx.ROOT.parent/"story_isolation"
PROTOCOL=Path(__file__).with_name("story_isolation_1221.md")
MODE="question_blocks"
ORDERS=("manual","auto","manual_reverse","auto_reverse")


class QuestionCache(Cache):
    def __init__(self, measure):
        super().__init__(measure)
        self.original_tag=self.tag
        root=Path(os.environ["HIGHLIGHTJEV_VALEN_PATH"])
        self.controls={name:file_digest(root/name) for name in (
            "config.json","compiler.py","runtime_model.py","modeling_valen.py","block_attention.py")}
        layers=Counter(read(root/"config.json")["text_config"]["layer_types"])
        if layers!=Counter(full_attention=8,linear_attention=24):
            raise ValueError("Different transformer")
        self.tag=digest([self.original_tag,self.controls,MODE])

    def load(self):
        initial=self.engine is None
        engine=super().load()
        if initial:
            if engine.model.full_attention_mask!="bbox_blocks":
                raise ValueError("Different original engine")
            engine.model.full_attention_mask=MODE
        if engine.model.full_attention_mask!=MODE:
            raise RuntimeError("Different native mask")
        return engine


def prepare():
    ctx.check_resource()
    cache=QuestionCache(False)
    prior.frozen()
    runs, old=job.locked()
    original,full=job.span.locked()
    states=full["records"]
    initial=read(ctx.ROOT/CODE/"inputs.json")
    prompts={k:old["prompts"][k] for k in ORDERS if k!="manual"}
    prompts["manual"]=dict(goal=initial["goals"]["manual"],questions=initial["questions"]["manual"])
    keys={}
    for name in ORDERS:
        requests=[job.request(row,prompts[name]) for row in states]
        source=original["runs"]["manual"] if name=="manual" else runs[name]
        if [api.request_key(cache.original_tag,*args) for args in requests]!=[r["key"] for r in source["rows"]]:
            raise ValueError("Old request changed")
        keys[name]=[api.request_key(cache.tag,*args) for args in requests]
    unique=len(set(z for seq in keys.values() for z in seq))
    if unique!=912:
        raise ValueError("Different request budget")
    data=dict(previous=digest(old),source=digest(full),mode=MODE,controls=cache.controls,tag=cache.tag,
              protocol=file_digest(PROTOCOL),logic=file_digest(__file__),requests=keys,prompts=prompts)
    save(ROOT/"inputs.json",data)
    print(MODE,"verified",unique,"paired inputs",flush=True)
    return data,states,original["runs"]["manual"]["rows"][0]["scores"]


def run(mode):
    seal,rows,example=prepare()
    if mode=="prepare":
        return
    if mode=="measure":
        ctx.check_resource()
        ctx.verify_device()
    cache=QuestionCache(mode=="measure")
    if cache.tag!=seal["tag"]:
        raise ValueError("Changed runtime")
    spec={k:(None,p) for k,p in example.items()}
    runs={}
    last=0.
    for name in ORDERS:
        stamps=[]
        results=[]
        for i,row in enumerate(rows):
            ctx.check_time()
            if time.monotonic()-last>6:
                ctx.check_resource()
                last=time.monotonic()
            args=job.request(row,seal["prompts"][name])
            ans,cost=api.call(cache,*args)
            if seal["requests"][name][i]!=cost["key"] or list(ans)!=list(args[2]):
                raise ValueError("Changed execution")
            results.append(dict(index=i,key=cost["key"],scores=ctx.pilot.combine(ans,spec)))
            stamps.append(cost)
            if i%60==0:
                print(name,i+1,len(rows),cache.added,flush=True)
        runs[name]=dict(rows=results,cost=trace_summary(stamps))
        save(ROOT/(name+".json"),dict(response=runs[name],inputs=digest(seal)))
    if cache.added>912 or mode=="replay" and cache.added:
        raise ValueError("Unexpected inference")
    save(ROOT/"answers.json",dict(runs=runs,inputs=digest(seal)))
    print("new",cache.added,flush=True)


def locked():
    seal=read(ROOT/"inputs.json")
    data=read(ROOT/"answers.json")
    if (seal["logic"]!=file_digest(__file__) or seal["protocol"]!=file_digest(PROTOCOL) or
            seal["previous"]!=digest(job.locked()[1]) or seal["tag"]!=QuestionCache(False).tag or
            data["inputs"]!=digest(seal)):
        raise ValueError("Changed experiment")
    for name in ORDERS:
        run=data["runs"][name]
        if (read(ROOT/(name+".json"))!=dict(response=run,inputs=digest(seal))
            or [r["key"] for r in run["rows"]]!=seal["requests"][name]):
            raise ValueError("Different decision record")
    return data["runs"]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","replay","measure"))
    mode=parser.parse_args().action
    run(mode)
    if mode!="prepare":
        locked()
