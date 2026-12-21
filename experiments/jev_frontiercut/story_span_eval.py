"""Measure alignment of the selected sound bites with local P05 development examples."""
import argparse

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from sv_joint_visible.replay import save
from . import story_span_plan as plan
from . import story_context_eval as tests

job = plan.job
CODE = plan.CODE
ROOT = job.ROOT / CODE
MEDIA = ROOT / "delivery"
assess = tests.old


def checks(matrix):
    full = matrix["answer"]
    comparisons = {method:tests.advance(full, rows) for method,rows in matrix.items() if method!="answer"}
    return dict(compared=comparisons, main=all(comparisons[z]["qualifies"] for z in ("mean","ranked")),
                chapter=all(comparisons[z]["qualifies"] for z in ("pooled","direct")))


def review():
    job.ctx.check_resource()
    grid=plan.frozen()
    answers=job.locked()[0]["runs"]["manual"]["rows"]
    ref=assess.story_evidence.examples(CODE)
    witnesses=assess.pairs.pairs(CODE)
    old=read(job.ctx.ROOT/CODE/"comparison.json")
    if old["proof"]["references"]!=digest(ref) or old["proof"]["witnesses"]!=digest(witnesses):
        raise ValueError("Reference changed")
    results={}
    timeline={}
    for target, methods in grid["timelines"].items():
        series={}
        for name, v in methods.items():
            q=assess.assess(CODE,v["plan"],ref,witnesses)
            q["indices"]=v["trace"]["path"]
            q["check_guest"]=[]
            for i in q["indices"]:
                labels=answers[i]["scores"]["guest"]
                if labels["no"]>max(labels["yes"],labels["unclear"]):
                    q["check_guest"].append(i)
            q["overlap"]=assess.overlap(methods["mean"]["plan"],v["plan"])
            series[name]=q
            if target=="330":
                results[name]=q
        timeline[target]=series
    summaries={n:[tests.condition(timeline[str(t)][n],CODE) for t in plan.BUDGETS] for n in plan.METHODS}
    for name in plan.METHODS:
        x=results[name]
        print(name,summaries[name],"elsewhere",x["anywhere"]["counts"],"wrong_chapter",x["misplaced"],
              "voice",x["check_guest"],flush=True)
    evidence=checks(summaries)
    report=dict(official=False,development=True, timeline=timeline,results=results,
                proof=dict(protocol=digest(grid),references=digest(ref),witnesses=digest(witnesses)),
                tests=evidence,summary=summaries)
    save(ROOT/"comparison.json",report)
    print("main",evidence["main"],"chapter",evidence["chapter"])


def playback(export):
    job.ctx.check_resource()
    grid=plan.frozen()
    plans={k:v["plan"] for k,v in grid["timelines"]["330"].items()}
    save(MEDIA/"plans.json",dict(plans=plans,seal=digest(grid)))
    if not export:
        return assess.audit_playback(CODE,MEDIA,plans,read(MEDIA/"movies.json"),read(ROOT/"comparison.json"))
    source=job.ctx.pilot.inputs(CODE)[0]
    if file_digest(source)!=job.base.frozen(CODE)["inputs"]["source"]:
        raise ValueError("Source drift")
    idx, previous=assess.media.archive(CODE,MEDIA,plans,skip=job.ROOT)
    physical=assess.media.plan.physical
    if physical(plans["mean"]) not in previous:
        raise ValueError("Missing previously rendered control")
    actual={k:previous.get(physical(v),v) for k,v in plans.items()}
    print("new",len(set(map(physical,plans.values()))-previous.keys()),flush=True)
    job.base.choice.export(CODE,source,actual,MEDIA,reuse=[idx])


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("step",choices=["review","export","audit"])
    step=p.parse_args().step
    if step=="review":
        review()
    else:
        playback(step=="export")
