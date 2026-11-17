"""Reference highlights are derived transparently from original human ratings."""
import numpy as np
import pytest

from merit_qvh.tvsum_annotations import annotation_reference


def reference(scores):
    return annotation_reference('video',2*len(scores)+.5,np.tile(np.asarray(scores)[:,None],(1,20)),dict(title='Official title'))


def test_reference_keeps_twenty_ratings_and_high_score_order():
    r=reference([1,2,3,4,5,4,3,2,1,5,4,3,2,1,2,3,4,5,3,2])
    assert [c['clip_id'] for c in r['selections']['GT_top5']]==[4,9,17,3,5]
    assert r['clips'][4]['ratings']==[5.]*20
    assert r['clips'][4]['start']==8 and r['clips'][4]['end']==10
    assert r['clips'][4]['mean_score']==5 and r['clips'][4]['std']==0
    assert r['source_labels_modified'] is False and r['model_calls']==0


def test_percentage_uses_floor_and_merges_only_adjacent_positive_clips():
    scores=[1.]*20;scores[4:6]=[5,5];scores[9]=5
    r=reference(scores)
    assert r['thresholds']['15']['positive_clip_ids']==[4,5,9]
    assert [(c['start'],c['end']) for c in r['selections']['GT15']]==[(8,12),(18,20)]
    assert r['thresholds']['15']['positive_clips']==3
    assert r['thresholds']['50']['positive_clips']==10
    assert len(r['selections']['GT_all'])==20


def test_gt_ties_are_explicit_and_never_depend_on_predictions():
    r=reference([3.]*20)
    assert r['thresholds']['15']['boundary_tie'] is True
    assert r['thresholds']['15']['positive_clip_ids']==[0,1,2]
    assert r['selections']['GT15'][0]['end']==6
    assert '不是官方唯一' in r['explanation']


@pytest.mark.parametrize('matrix,duration',[(np.ones((20,19)),40),(np.ones((20,20))*6,40),(np.full((20,20),np.nan),40),(np.ones((20,20)),39)])
def test_invalid_or_misaligned_annotation_rejected(matrix,duration):
    with pytest.raises(ValueError):annotation_reference('video',duration,matrix,{})
