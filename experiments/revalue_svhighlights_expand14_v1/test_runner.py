"""CPU simulations of durable baseline bookkeeping; no CUDA or model calls."""
import json
import os
import sys
import time
import types
from pathlib import Path
import pytest
import worker
import supervise
from util import read,write,sha,digest


@pytest.fixture
def simulated(monkeypatch,tmp_path):
    folder=tmp_path/'workers/fixture';folder.mkdir(parents=True)
    write(tmp_path/'manifest.json',{})
    device=dict(index=0,uuid='GPU-fixture',pci_bus_id='fixture')
    write(folder/'launch.json',dict(nonce='cpu-fixture',gpu_index=0,gpu_uuid='GPU-fixture',
        device_mapping=device,supervisor_pid=os.getppid(),manifest_sha256=sha(tmp_path/'manifest.json'),
        deadline_monotonic=time.monotonic()+300))
    for k,v in dict(SV_SPARSE_VID='fixture',SV_SPARSE_RUN=str(tmp_path),SV_SPARSE_NONCE='cpu-fixture',
                    CUDA_VISIBLE_DEVICES='0',CUDA_DEVICE_ORDER='PCI_BUS_ID').items():monkeypatch.setenv(k,v)
    monkeypatch.setattr(worker,'ROOT',tmp_path)
    monkeypatch.setattr(worker,'gt_guard',lambda:None)
    monkeypatch.setattr(worker,'check_freeze',lambda:None)
    monkeypatch.setattr(worker.os,'getsid',lambda p:os.getpid())
    monkeypatch.setattr(supervise,'idle',lambda u:True)
    monkeypatch.setattr(supervise,'numeric_device',lambda u:device)
    fake_torch=types.SimpleNamespace(set_num_threads=lambda n:None,cuda=types.SimpleNamespace(
        device_count=lambda:1,get_device_properties=lambda i:types.SimpleNamespace(uuid='fixture')))
    monkeypatch.setitem(sys.modules,'torch',fake_torch)
    sys.path.insert(0,str(Path(__file__).parent/'reze'))
    import shared
    from reze_core import extract_pyes
    segments=[(float(i*3),float((i+1)*3)) for i in range(17)]
    desc=dict(segments=segments,vid='fixture')
    class Video:
        def __init__(self,row):self.segments=segments
        def describe(self):return desc
        def read(self,start,size):
            n=len(self.segments[start:start+size])
            return [object()]*n,dict(model_rgb_sha256=['cpu-fixture']*n)
    monkeypatch.setitem(sys.modules,'media',types.SimpleNamespace(StreamVideo=Video))
    calls=[]
    state={'fail_second':False}
    def score(engine,sampling,requests,ids):
        calls.append(len(requests))
        if state['fail_second'] and len(calls)==2:raise RuntimeError('synthetic generation failure')
        p,mode=extract_pyes({9454:-.5,2753:-1.},9454,2753)
        return [dict(pyes=p,score_mode=mode,prompt_tokens=3,
            top20=[dict(id=9454,logprob=-.5),dict(id=2753,logprob=-1.)]) for _ in requests],.001
    fake_backend=types.SimpleNamespace(make_engine=lambda model:(None,None,None,{'Yes':9454,'No':2753}),
        make_request=lambda tokenizer,query,clip:object(),score_requests=score)
    monkeypatch.setitem(sys.modules,'reze_backend',fake_backend)
    row=dict(vid='fixture',query='fixture',duration=51.,n_clips=26)
    write(tmp_path/'baseline_artifacts/binding.json',{})
    (tmp_path/'baseline_artifacts/inference.jsonl').write_text(json.dumps(row)+'\n')
    write(tmp_path/'cpu_preflight.json',dict(videos=[dict(vid='fixture',description=desc)]))
    return tmp_path,calls,state


def test_all_baseline_windows_counted_once_and_full_grid_exported(simulated):
    root,calls,_=simulated
    worker.main()
    assert calls==[16,1]
    ledger=read(root/'workers/fixture/ledger.json')
    assert sum(a['count'] for a in ledger['attempts'])==17
    assert sum(a['charged_tokens'] for a in ledger['attempts'])==68
    assert len(read(root/'baseline_artifacts/predictions/fixture.json')['pred_saliency_scores'])==26
    assert read(root/'workers/fixture/inference_complete.json')['attempts']==17


def test_failure_keeps_reservation_and_never_retries_or_exports_prediction(simulated):
    root,calls,state=simulated;state['fail_second']=True
    with pytest.raises(RuntimeError,match='synthetic generation failure'):worker.main()
    assert calls==[16,1]
    ledger=read(root/'workers/fixture/ledger.json')
    assert [a['status'] for a in ledger['attempts']]==['complete','runtime_error']
    assert ledger['attempts'][1]['charged_tokens']==4096
    assert (root/'chunks/fixture/000000.json').exists()
    assert not (root/'baseline_artifacts/predictions/fixture.json').exists()
    assert not (root/'workers/fixture/inference_complete.json').exists()


def test_frozen_reze_backend_is_byte_identical():
    here=Path(__file__).parent/'reze'
    old=Path('/ssd/linyifei/qvhighlights-zeroshot/reze_svhighlights_pilot7_gpu5_v2/source_snapshot')
    for name in ('media.py','shared.py','vendor/reze_backend.py','vendor/reze_core.py'):
        assert sha(here/name)==sha(old/name)
