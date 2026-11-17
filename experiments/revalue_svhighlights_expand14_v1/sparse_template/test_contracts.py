"""Synthetic CPU regressions; never model predictions or semantic labels."""
import copy
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest
from util import ROOT, LIMITS, read, sha, digest
from core import *
from fact.contract import inspect_choices, export_scores
from fact.fact_contract import inspect_facts, assemble_facts, inspect_bound_choices
from verifier.contract import mock_response, inspect
from supervise import identity, cleanup


@pytest.fixture(scope='module')
def row():
    return read(ROOT/'inputs'/'soccer_39'/'row.json')


@pytest.fixture(scope='module')
def pair(row):
    return build_pairs(row,order(row['scores']),None,[],len)[0]


def test_frozen_scope_and_actual_pts():
    receipt=read(ROOT/'input_receipt.json')
    assert len(receipt['vids'])==14
    for vid in receipt['vids']:
        row=read(ROOT/'inputs'/vid/'row.json')
        assert sha(ROOT/'inputs'/vid/'row.json')==receipt['rows'][vid]
        assert len(row['groups'])==8 and all(len(g)==8 for g in row['groups'])
        assert len(row['global_positions'])==64 and len(row['selection_positions'])<=84
        assert set(row['original_top5'])<=set(row['candidate_clips'])
        for choice in row['choice_map'].values():
            assert 2*choice['clip_id']<=choice['pts']<min(row['grid_duration'],2*(choice['clip_id']+1))
        assert len(row['scores'])==row['clip_count']


def test_pool_gt_independent_and_spacing():
    scores=[1-i/100 for i in range(100)]
    pool=candidates(scores)
    assert pool[:5]==list(range(5)) and len(pool)==20 and len(set(pool))==20
    assert candidates(scores)==pool


def test_input_hash_rejects_pixel_change(row):
    modified=copy.deepcopy(row)
    p=row['selection_positions'][0]
    modified['frames'][p]['pixel_sha256']='0'*64
    with pytest.raises(ValueError,match='pixels'):
        load_images(modified,[p])


def test_far_apart_fact_cannot_be_one_local_event():
    frames={'f0000':{'pts':1},'f0001':{'pts':150}}
    fact=dict(frame_ids=['f0000','f0001'],event_family='run',text='A person runs.',
        visibility='clear',missing_evidence='')
    assert inspect_facts(json.dumps({'facts':[fact]}),frames)['status']=='invalid'
    fact['frame_ids']=['f0000']
    assert inspect_facts(json.dumps({'facts':[fact]}),frames)['status']=='complete'


def test_nonlocal_fact_selection_rejected(row):
    choice=next(iter(row['choice_map']))
    raw=json.dumps(dict(picks=[dict(choice_id=choice,tier=0,fact_ids=['g00.f00'],reason='Visible result')],missing_evidence=''))
    views=dict(fact_ids=['g00.f00'],bank={'facts':[dict(id='g00.f00',pts=[-100]) ]})
    assert inspect_bound_choices(raw,row,views)['status']=='invalid'


def test_empty_selection_preserves_full_baseline(row):
    inspected=inspect_choices('{"picks":[],"missing_evidence":""}',row['choice_map'],row['clip_count'],())
    assert inspected['status']=='complete'
    ranking=intended_order(row['scores'],inspected['parsed']['groups'])
    result=scores_for_order(row['scores'],ranking)
    assert result['native']==row['scores']


def test_stable_export_preserves_scores_and_ties(row):
    c=row['candidate_clips'][-1];groups=[{'clip_ids':[c]}]
    ranking=intended_order(row['scores'],groups)
    result=scores_for_order(row['scores'],ranking)
    assert result['native']==export_scores(row['scores'],groups)
    assert sorted(result['native'])==sorted(row['scores'])
    assert order(result['rank_sensitivity'])==ranking
    # Native ties need not reflect intended promotion; sensitivity must do so.
    scores=[1.]*20;ranking=[19]+list(range(19))
    r=scores_for_order(scores,ranking)
    assert order(r['native'])!=ranking and order(r['rank_sensitivity'])==ranking


def test_uncertainty_not_counterevidence(pair):
    raw=mock_response(pair)
    result=inspect(json.dumps(raw),pair,'V_verify')
    assert result['status']=='complete'
    result['technical_status']=result['status']
    from verifier.selection_integrate import eligibility
    assert eligibility(pair,result)==(False,'undecided_insufficient')


def test_v15_negative_dependency_remains_strict(pair):
    raw=mock_response(pair)
    raw['A']['q']['O'][1]=['c','A.O1','No visible added value']
    result=inspect(json.dumps(raw),pair,'V_verify')
    assert result['status']=='invalid'


def test_pair_integrator_invalid_is_noop(row):
    ranking=order(row['scores']);pairs=build_pairs(row,ranking,None,[],len)
    out,traces=integrate(ranking,pairs,{p['pair_id']:{'technical_status':'invalid'} for p in pairs})
    assert out==ranking and not any(t['accepted'] for t in traces)


def test_pair_integrator_accepts_only_local_two_sided_support(row):
    from verifier.selection_integrate import eligibility
    ranking=order(row['scores']);pairs=build_pairs(row,ranking,None,[],len);p=pairs[0]
    other='B' if p['base_side']=='A' else 'A'
    parsed={s:dict(state='supported',contribution='supported',frames=p[s]['local_frame_ids'][:1]) for s in ('A','B')}
    parsed['comparison']=dict(verdict=other,A_frames=p['A']['local_frame_ids'][:1],B_frames=p['B']['local_frame_ids'][:1])
    output={'technical_status':'complete','parsed':parsed}
    assert eligibility(p,output)[0]
    new,traces=integrate(ranking,pairs,{p['pair_id']:output})
    assert new[0]==p['alternative_clip_id'] and sorted(new)==sorted(ranking)
    output['parsed'][other]['frames']=['f9999']
    assert not eligibility(p,output)[0]


def test_inference_gt_open_guard():
    code="from util import gt_guard; gt_guard(); open('/tmp/label.json')"
    result=subprocess.run([sys.executable,'-c',code],text=True,capture_output=True)
    assert result.returncode!=0 and 'Ground truth/evaluation access forbidden' in result.stderr


def test_cpu_owned_cleanup_does_not_signal_sibling():
    nonce='cpu-contract-fixture'
    env=dict(os.environ,SV_SPARSE_RUN=str(ROOT),SV_SPARSE_NONCE=nonce)
    owned=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],env=env,start_new_session=True)
    sibling=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],start_new_session=True)
    try:
        job=dict(process=owned,nonce=nonce,known={owned.pid:identity(owned.pid)})
        assert cleanup(job)==[]
        owned.wait(timeout=5)
        assert sibling.poll() is None
    finally:
        if owned.poll() is None:owned.kill()
        owned.wait()
        sibling.terminate();sibling.wait(timeout=5)


def test_scope_accounting_has_no_inherited_budget():
    assert 14*(8+2+2*5)==LIMITS['attempts']==280
    assert LIMITS['workers']==14 and LIMITS['concurrent_gpus']==4 and LIMITS['retries']==0
    assert LIMITS['gpu_seconds']==4*LIMITS['workers']*LIMITS['worker_seconds']


def test_known_tp4_engine_profile_and_actual_context():
    from util import MODEL, ENGINE, CONTEXT
    cfg=read(Path(MODEL)/'config.json')
    assert cfg['architectures']==['Qwen3_5ForConditionalGeneration']
    assert ENGINE['tensor_parallel_size']==4 and ENGINE['max_model_len']==32768
    assert CONTEXT==16384 and ENGINE['max_num_seqs']==1
    assert ENGINE['structured_outputs_config']['disable_any_whitespace'] is False


def test_frame_transform_and_selection_pair_separation(row):
    assert all(tuple(f['size'])==(384,224) for f in row['frames'])
    assert set(row['global_positions'])<=set(row['selection_positions'])
    for pair in build_pairs(row,order(row['scores']),None,[],len):
        assert len(pair['positions'])<=12
        for side in ('A','B'):
            assert pair[side]['local_frame_ids']


def test_integer_mask_compatible_with_installed_vllm(monkeypatch):
    from supervise import numeric_device
    from util import GPUS
    from vllm.platforms.cuda import CudaPlatformBase
    for uuid in GPUS:
        device=numeric_device(uuid)
        monkeypatch.setenv('CUDA_VISIBLE_DEVICES',str(device['index']))
        assert CudaPlatformBase.device_id_to_physical_device_id(0)==device['index']


def test_native_evaluator_refuses_wrong_grid():
    from evaluate import metric
    with pytest.raises(ValueError,match='Exact grid required'):
        metric({'fixture':[.5,.2]}, {'fixture':[1]})
