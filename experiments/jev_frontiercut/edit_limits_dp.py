"""Post hoc feasibility bounds. No score, template, runner or candidate-generation imports."""

import bisect
from itertools import combinations

import numpy as np

from .story_matched_dp import ticks


def wins(mask):
    """Each successive pair of bits encodes complementary parts of one chapter topic."""
    return mask.bit_count(), (mask & (mask >> 1) & 0x55).bit_count()


def chapter_bound(spans, masks, targets, primary, gap=.30):
    """Exact ordered interview ceiling. Within an ordered chapter combine the two masks first.

    DP rows indexed by last legal end, columns by total source ticks. Maximize the main
    count, then the other count. No matching between chapter masks can create credit.
    With targets=None, each pair costs a single tick so duration is unrestricted.
    """
    n=len(spans)
    if (len(masks)!=3 or any(len(m)!=n or any(not 0<=x<256 for x in m) for m in masks)
            or primary not in ("parts","pairs") or gap<=0 or not n):
        raise ValueError("Wrong interview problem")
    durations=[ticks(s,e) for s,e in spans]
    ends=sorted(set(b for _,b in spans))
    codes={e:i+1 for i,e in enumerate(ends)}
    before=[bisect.bisect_right(ends,s-gap+1e-9) for s,_ in spans]
    pairs=[]
    for i,j in combinations(sorted(range(n),key=lambda x:spans[x]),2):
        if spans[j][0]-spans[i][1] < gap-1e-9:
            continue
        dt=1 if targets is None else durations[i]+durations[j]
        gain=[]
        for m in masks:
            nparts, npairs = wins(m[i]|m[j])
            gain.append(25*nparts+npairs if primary=="parts" else 25*npairs+nparts)
        pairs.append((before[i],codes[spans[j][1]],dt,i,j,gain))
    targets = [3] if targets is None else list(targets)
    if not pairs or not targets or any(t<=0 for t in targets):
        return {}
    mx=max(targets)
    low=min(p[2] for p in pairs)
    high=max(p[2] for p in pairs)
    empty=-2000
    rows=len(ends)+1
    first=np.full((rows,min(mx,high)+1),empty,dtype=np.int16)
    second=np.full((rows,min(mx,2*high)+1),empty,dtype=np.int16)
    for _,q,t,_,_,v in pairs:
        if t<=mx:
            first[q,t]=max(first[q,t],v[0])
    np.maximum.accumulate(first,axis=0,out=first)
    for q,j,t,_,_,v in pairs:
        l=max(low,min(targets)-high-t)
        h=min(first.shape[1],second.shape[1]-t,mx-t-low+1)
        if h>l:
            dest=second[j,l+t:h+t]
            np.maximum(dest,first[q,l:h]+v[1],out=dest)
    np.maximum.accumulate(second,axis=0,out=second)
    results={}
    for t in targets:
        best=-1
        arg=None
        for q,j,dt,x,y,v in pairs:
            if not 0<=t-dt<second.shape[1]:
                continue
            val=int(second[q,t-dt])+v[2]
            if val>best:
                best=val
                arg=(q,dt,x,y)
        if arg is None:
            continue
        upper,dt,x,y=arg
        path=[x,y]
        rem=t-dt
        for k in [1,0]:
            expected=int((second if k else first)[upper,rem])
            for q,j,dt,x,y,v in pairs:
                if j>upper or dt>rem or (not k and dt!=rem) or (k and rem-dt>=first.shape[1]):
                    continue
                if v[k]+(int(first[q,rem-dt]) if k else 0)==expected:
                    path[:0]=[x,y]
                    upper=q
                    rem-=dt
                    break
            else:
                raise RuntimeError("Missing traceback")
        if rem or len(path)!=6 or any(spans[b][0]-spans[a][1]<gap-1e-9 for a,b in zip(path,path[1:])):
            raise RuntimeError("Bad interview traceback")
        hit=[wins(m[path[k*2]]|m[path[k*2+1]]) for k,m in enumerate(masks)]
        parts=sum(item[0] for item in hit)
        whole=sum(item[1] for item in hit)
        if best!=(25*parts+whole if primary=="parts" else 25*whole+parts):
            raise RuntimeError("Inconsistent interview optimum")
        results[t]=dict(path=path,parts=parts,pairs=whole,by_chapter=[list(row) for row in hit])
    return results


def clip_mask(lo,hi,anchors):
    return sum(1<<j for j,(s,e) in enumerate(anchors) if lo<=s and e<=hi)


def film_bound(spans,anchors,targets, *, required=0, count=11, blocks=5, low=.30, high=.75):
    """All attainable final candidates and maximum complete witnesses.

    Enumerate continuous runs instead of scoring cells independently: a sentence may
    straddle a cut between two touching selected cells. Earlier DP layers keep the
    best value for each allowed source prefix, cell count and elapsed centiseconds.
    """
    n=len(spans)
    if (not 1<=blocks<=count<=n or not targets or min(targets)<=0 or len(anchors)>9
        or not 0<=required<1<<len(anchors) or any(b>x for (_,b),(x,_) in zip(spans,spans[1:]))
        or any(not 0<=a<b for a,b in anchors)):
        raise ValueError("Wrong film problem")
    durations=[ticks(a,b) for a,b in spans]
    ends=[b for a,b in spans]
    cap=max(targets)
    positions=[(a+b)/(2*ends[-1]) for a,b in spans]
    options=[]
    # One required line outranks all possible gains in other dialogue.
    def utility(mask):
        return 10*(mask&required).bit_count()+mask.bit_count()
    for start,(a,_) in enumerate(spans):
        prev=bisect.bisect_left(ends,a)
        w=0
        for end in range(start,min(start+count-blocks+1,n)):
            if end>start and ends[end-1]!=spans[end][0]:
                break
            w+=durations[end]
            if w>cap:
                break
            mask=clip_mask(a,ends[end],anchors)
            options.append((start,end,prev,end+1-start,w,utility(mask)))
    # A negative score is unreachable. Adding up to 99 points never makes it feasible.
    layers={}
    finals={t:{} for t in targets}
    for step in range(1,blocks+1):
        if step==blocks:
            length_set=[count]
        else:
            length_set=range(step,count-(blocks-step)+1)
        for used in length_set:
            if step!=blocks:
                table=np.full((n+1,cap+1),-120,dtype=np.int8)
            for start,end,before,width,w,bonus in options:
                if width>used or (step==1 and (width!=used or positions[start]>low)):
                    continue
                if step>1 and (step-1,used-width) not in layers:
                    continue
                if step==blocks:
                    if positions[end]<high:
                        continue
                    for t in targets:
                        if w>t or (step==1 and w!=t):
                            continue
                        prior=int(layers[step-1,used-width][before,t-w]) if step>1 else 0
                        if prior<0:
                            continue
                        if prior+bonus>finals[t].get(end,(-1,))[0]:
                            finals[t][end]=(prior+bonus,start,before,width,w)
                elif step==1:
                    table[end+1,w]=max(table[end+1,w],bonus)
                else:
                    last=layers[step-1,used-width][before,:-w]
                    dest=table[end+1,w:]
                    np.maximum(dest,last+bonus,out=dest)
            if step!=blocks:
                np.maximum.accumulate(table,axis=0,out=table)
                layers[step,used]=table
    results={t:{} for t in targets}
    for t,table in finals.items():
        for last,(v,start,before,size,w) in table.items():
            path=list(range(start,last+1))
            cuts=[[spans[start][0],spans[last][1]]]
            end_cap=before
            left=t-w
            slots=count-size
            for step in range(blocks-1,0,-1):
                needed=int(layers[step,slots][end_cap,left])
                for i,j,b,width,cost,gain in options:
                    if j>=end_cap or cost>left or width>slots:
                        continue
                    if step==1:
                        if positions[i]>low or cost!=left or width!=slots:
                            continue
                        prev=0
                    else:
                        if (step-1,slots-width) not in layers:
                            continue
                        prev=int(layers[step-1,slots-width][b,left-cost])
                    if prev>=0 and prev+gain==needed:
                        path[:0]=list(range(i,j+1))
                        cuts.insert(0,[spans[i][0],spans[j][1]])
                        left-=cost
                        slots-=width
                        end_cap=b
                        break
                else:
                    raise RuntimeError("Missing film run")
            mask=sum(clip_mask(lo,hi,anchors) for lo,hi in cuts)
            if (left or slots or len(path)!=count or len(cuts)!=blocks or path[-1]!=last or utility(mask)!=v
                or any(b>=s for (_,b),(s,_) in zip(cuts,cuts[1:]))):
                raise RuntimeError("Inconsistent film path")
            results[t][last]=dict(path=path,cuts=cuts,mask=mask,count=mask.bit_count(),
                                  has_required=(mask & required)==required)
    return results
