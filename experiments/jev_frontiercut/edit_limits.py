"""Diagnostic ceilings only. No timeline or oracle labels are exported for model use."""
import math
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from sv_joint_visible.replay import save

from . import edit_limits_dp as dp
from . import p01_equal_eval as ball
from . import p01_restart as restart
from . import story_keep_eval as film
from . import story_topic_plan as speech

ctx=speech.ctx
ROOT=ctx.ROOT.parent/"diagnostic_limits"
PROTOCOL=Path(__file__).with_name("edit_limits_1221.md")


def cover(event,start,end,strict):
    a,b,c=(event[k] for k in ("start_s","action_s","end_s"))
    if strict:
        return start<=a and c<=end
    mid=(b+c)/2
    phases=((a,min(c,max(b,a+.25))),(b,min(c,max(mid,b+.25))),(max(a,min(mid,c-.25)),c))
    return all(max(0,min(end,y)-max(start,x)) >= .80*(y-x)-1e-9 for x,y in phases)


def rim_bound(windows,events,ids,n,strict):
    # No event can be credited twice by strictly separated selected intervals,
    # since each would have to keep more than half of the same phase.
    score=[0]+[-10000]*n
    past=[score]
    stops=[]
    eligible=set()
    import bisect
    for i in sorted(ids):
        a,b=windows[i]["start"]-3,windows[i]["end"]+1.5
        if a<0 or b>windows[-1]["end"]:
            continue
        found={e["id"] for e in events if cover(e,a,b,strict)}
        eligible.update(found)
        before=past[bisect.bisect_left(stops,a)]
        score=[0]+[max(score[j],before[j-1]+len(found)) for j in range(1,n+1)]
        past.append(score)
        stops.append(b)
    if score[n]<0:
        raise ValueError("Infeasible fixed number of clips")
    return [len(eligible),score[n]]


def basketball():
    data=read(restart.ROOT/"inputs.json")
    reference=read(ball.BASE/"reference/strict.json")
    if reference["input_sha256"]!=data["source"]:
        raise ValueError("Different game")
    obs=read(ball.eq.rev.ROOTS["manual"]/"scores.json")["rows"]
    events=reference["events"]
    groups=dict(all=range(len(obs)),**data["groups"])
    if len(obs)!=726 or len(events)!=20 or any(
        right["start_s"]-left["end_s"]<=9.5 for left,right in zip(events,events[1:])
    ):
        raise ValueError("Changed events")
    return {k:{str(n):{label:rim_bound(obs,events,group,n,strict)
            for label,strict in [("whole",True),("phases",False)]}
            for n in (8,17)} for k,group in groups.items()}


def part_masks(windows,ref):
    names=sorted({x.rsplit("-",1)[0] for x in ref})
    masks=[]
    for key in "ABC":
        parts=[p for p in names if p.startswith(key)]
        if len(parts)!=8 or any(x[-2:]!="-0" or y!=x[:-1]+"1" for x,y in zip(parts[::2],parts[1::2])):
            raise ValueError("P05 reference shape")
        masks.append([sum(1<<k for k,id_ in enumerate(parts) if any(name.startswith(id_+"-")
            and a<=left and right<=b for name,(left,right) in ref.items())) for a,b in windows])
    return masks


def interview():
    grid=speech.frozen()
    data=speech.job.span.locked()[1]
    rows=data["records"]
    spans=[(x["start"],x["end"]) for x in rows]
    evidence=film.assess.story_evidence.examples("P05")
    masks=part_masks(spans,evidence)
    counts=[len(set().union(*({i for i in range(8) if m&(1<<i)} for m in channel))) for channel in masks]
    output=dict(covered=counts,budget={})
    source={100*(n-speech.prior.CARDS):str(n) for n in speech.prior.BUDGETS}
    for measure in ("parts","pairs"):
        for targets in (list(source),None):
            ctx.check_resource()
            rows=dp.chapter_bound(spans,masks,targets,measure)
            for t,solution in rows.items():
                cut=[spans[i] for i in solution.pop("path")]
                plan=dict(chapters=[dict(cuts=cut[j:j+2]) for j in (0,2,4)])
                count=film.assess.facts.interview(plan,evidence)["chapter"]["counts"]
                if count[1:]!=[solution["parts"],solution["pairs"]]:
                    raise ValueError("Independent content check failed")
                if targets and sum(dp.ticks(*x) for x in cut)!=t:
                    raise ValueError("Unmatched durations")
                name=source[t] if targets else "free"
                output["budget"].setdefault(name,{})[measure]=solution
    for n,versions in grid["timelines"].items():
        limit=output["budget"][n]
        for v in versions.values():
            count=film.assess.facts.interview(v["plan"],evidence)["chapter"]["counts"]
            if count[1]>limit["parts"]["parts"] or count[2]>limit["pairs"]["pairs"]:
                raise ValueError("A model exceeded the ceiling")
    return output


def movie():
    previous=film.job.frozen()
    combined=film.keep.frozen()
    prior=read(film.job.ROOT/"P08"/"comparison.json")
    recent=read(film.FOLDER/"comparison.json")
    if recent["proof"]!=dict(protocol=digest(combined),prior=digest(prior)):
        raise ValueError("Changed film diagnosis")
    _,obs,_,_=ctx.prepare("P08")
    spans=[(z["start"],z["end"]) for z in obs]
    examples=film.assess.story_evidence.examples("P08")
    if prior["proof"]["references"]!=digest(examples):
        raise ValueError("Different anchors")
    ticks=[100*n for n in film.job.LENGTHS]
    item=list(examples)
    def priority(plot):
        return sum(1<<item.index(s) for s in set(plot))
    asked={priority(row["joint"]["plot"]+[item[-1]]) for m in prior["timeline"].values() for row in m.values()}
    bounds={}
    for req in sorted(asked|{0}):
        ctx.check_resource()
        table=dp.film_bound(spans,list(examples.values()),ticks,required=req)
        for t,options in table.items():
            if set(options)!=set(map(int,previous["brief"][str(t//100)]["options"])):
                raise ValueError("Feasibility does not match original DP")
            for r in options.values():
                check=film.assess.story_evidence.trace(r["cuts"],examples)["complete"]
                if (priority(check)!=r["mask"] or len(check)!=r["count"] or
                    sum(dp.ticks(*spans[i]) for i in r["path"])!=t):
                    raise ValueError("Different dialogue coverage or duration")
        bounds[req]=table
    report={}
    for t in ticks:
        n=str(t//100)
        best=bounds[0][t]
        results={}
        for mode,sub in previous.items():
            joint,jev=(sub[n]["choices"][k] for k in ("joint","jev"))
            old=prior["timeline"][mode][n]
            target=priority(old["joint"]["plot"]+[item[-1]])
            trial=bounds[target][t][jev]
            results[mode]=dict(joint=joint,jev=jev, joint_best=best[joint]["count"],
                    jev_best=best[jev]["count"],old=old["joint"]["count"],fixed=old["jev"]["count"],
                    has_ending=old["jev"]["final_clip"],
                    possible=trial["has_required"],also_in_final=trial["has_required"] and
                    bool(film.assess.story_evidence.trace([trial["cuts"][-1]],examples)["complete"] and
                    item[-1] in film.assess.story_evidence.trace([trial["cuts"][-1]],examples)["complete"]))
            if old["jev"]["count"]>best[jev]["count"] or old["joint"]["count"]>best[joint]["count"]:
                raise ValueError("A model exceeded ceiling")
        report[n]=dict(free=max(r["count"] for r in best.values()),legal=len(best),cases=results)
    return report


def main():
    ctx.check_resource()
    frozen=speech.frozen()
    proof=dict(questions=digest(frozen),rules=file_digest(PROTOCOL),program=file_digest(__file__),
               dp=file_digest(dp.__file__),prior=digest(film.keep.frozen()))
    a=basketball()
    b=interview()
    c=movie()
    save(ROOT/"results.json",dict(development=True,official=False,diagnostic_only=True,
        proof=proof,basketball=a,interview=b,film=c))
    print("P01",a)
    print("P05",b["covered"],[(n,k["parts"]["parts"],k["pairs"]["pairs"]) for n,k in b["budget"].items()])
    print("P08",[(n,r["free"],r["legal"]) for n,r in c.items()])
    for m,r in c["240"]["cases"].items():
        print(m,r)


if __name__=="__main__":
    main()
