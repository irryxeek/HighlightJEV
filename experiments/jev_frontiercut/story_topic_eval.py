"""Compare automatic decision questions and simple retrieval on exactly the same task."""
import argparse
from highlightjev.campaign import read
from highlightjev.contracts import digest,file_digest
from sv_joint_visible.replay import save
from . import story_span_eval as prior
from . import story_topic_plan as plan
from . import story_safe_delivery

job=plan.job
CODE=plan.CODE
ROOT=job.ROOT/CODE
MEDIA=ROOT/"delivery"
assess=prior.assess


def checks(summary):
    comparisons={}
    for channel in ("auto","auto_reverse","manual","manual_reverse"):
        compared={tag:prior.tests.advance(summary[channel],summary[tag])
                  for tag in ("small","ranked","pooled","word","char","direct")}
        comparisons[channel]=dict(
            compared=compared,
            main=all(compared[z]["qualifies"] for z in ("small","ranked")),
            lexical=all(compared[z]["qualifies"] for z in ("word","char")),
        )
    comparisons["order"]={k:all(comparisons[q][k] for q in ("auto","auto_reverse")) for k in ("main","lexical")}
    return comparisons


def review():
    job.ctx.check_resource()
    grid=plan.frozen()
    old=read(prior.ROOT/"comparison.json")
    ref=assess.story_evidence.examples(CODE)
    witnesses=assess.pairs.pairs(CODE)
    if old["proof"]!=dict(protocol=digest(plan.prior.frozen()),references=digest(ref),witnesses=digest(witnesses)):
        raise ValueError("Review inputs changed")
    timeline={}
    for clock,methods in grid["timelines"].items():
        series={}
        for name,x in methods.items():
            q=assess.assess(CODE,x["plan"],ref,witnesses)
            q.update(indices=x["trace"]["path"],overlap=assess.overlap(methods["manual"]["plan"],x["plan"]))
            series[name]=q
        for now,before in (("manual","answer"),("direct","direct")):
            for k in ("chapter","indices","anywhere","misplaced","linked"):
                if series[now][k]!=old["timeline"][clock][before][k]:
                    raise ValueError("Inconsistent earlier assessment")
        timeline[clock]=series
    results=timeline["330"]
    summary={k:[prior.tests.condition(timeline[str(t)][k],CODE) for t in plan.prior.BUDGETS] for k in plan.METHODS}
    for name,x in results.items():
        print(name,summary[name],"elsewhere",x["anywhere"]["counts"],"wrong_chapter",x["misplaced"])
    tests=checks(summary)
    report=dict(official=False,development=True, proof=dict(protocol=digest(grid),previous=digest(old)),
                results=results,timeline=timeline,tests=tests,summary=summary)
    save(ROOT/"comparison.json",report)
    print(tests["order"])


def playback(export):
    job.ctx.check_resource()
    grid=plan.frozen()
    plans={k:v["plan"] for k,v in grid["timelines"]["330"].items()}
    save(MEDIA/"plans.json",dict(plans=plans,seal=digest(grid)))
    if not export:
        return assess.audit_playback(CODE,MEDIA,plans,read(MEDIA/"movies.json"),read(ROOT/"comparison.json"))
    source=job.ctx.pilot.inputs(CODE)[0]
    if file_digest(source)!=job.base.frozen(CODE)["inputs"]["source"]:
        raise ValueError("Source changed")
    index,previous=assess.media.archive(CODE,MEDIA,plans,skip=job.ROOT)
    physical=assess.media.plan.physical
    if any(physical(plans[k]) not in previous for k in ("manual","direct")):
        raise ValueError("Expected two previous controls")
    print("new",len(set(map(physical,plans.values()))-previous.keys()),flush=True)
    story_safe_delivery.interview(source,MEDIA,plans,index)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("step",choices=["review","export","audit"])
    step=p.parse_args().step
    if step=="review":
        review()
    else:
        playback(step=="export")
