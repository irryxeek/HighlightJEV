"""TVSum's twenty importance ratings and explicitly derived playback references."""
from __future__ import annotations

import math
import numpy as np


def annotation_reference(vid, duration, annotations, source):
    values=np.asarray(annotations,dtype=float)
    if (values.ndim!=2 or values.shape[1]!=20 or len(values)<7
            or not np.isfinite(values).all() or np.any((values<1)|(values>5))
            or not math.isfinite(duration) or duration < 2*len(values)):
        raise ValueError('Expected the original complete TVSum N x 20 rating matrix')
    means=values.mean(axis=1)
    order=np.lexsort((np.arange(len(values)),-means)).tolist()
    clips=[dict(clip_id=i,start=2*i,end=min(2*i+2,duration),mean_score=float(means[i]),
                ratings=values[i].tolist(),std=float(values[i].std())) for i in range(len(values))]

    def merge(ids, prefix):
        groups=[]
        for clip_id in sorted(ids):
            if groups and groups[-1][-1]+1==clip_id:groups[-1].append(clip_id)
            else:groups.append([clip_id])
        return [dict(clip_id=f'{prefix}_{j}',clip_ids=group,start=2*group[0],end=2*(group[-1]+1),
                     mean_score=float(means[group].mean())) for j,group in enumerate(groups)]

    selections={'GT_top5':[clips[i] for i in order[:5]],'GT_all':clips}
    thresholds={}
    for percentage in (15,50):
        count=len(values)*percentage//100
        ids=order[:count]
        selections[f'GT{percentage}']=merge(ids,f'gt{percentage}')
        thresholds[str(percentage)]=dict(positive_clips=count,total_clips=len(values),
            boundary_score=float(means[order[count-1]]),
            boundary_tie=bool(means[order[count-1]]==means[order[count]]),
            positive_clip_ids=sorted(ids),contiguous_intervals=len(selections[f'GT{percentage}']))
    return dict(vid=vid,available=True,title=source.get('title',''),domain=source.get('domain',''),
        annotators=20,rating_range=[1,5],grid_seconds=2,clip_count=len(clips),duration=duration,
        clips=clips,selections=selections,thresholds=thresholds,source=source,
        explanation='官方采集的是20人对片段的重要性评分。本页使用实验冻结的UMT作者2秒标注副本；均分Top-5及最高15%/50%区间为由评分导出的浏览参考，不是官方唯一的人工起止区间。',
        derivation='20人均分降序；GT同分按时间索引升序；比例取floor(N*p)；相邻入选2秒格合并，仅供回放。',
        source_labels_modified=False,model_calls=0)
