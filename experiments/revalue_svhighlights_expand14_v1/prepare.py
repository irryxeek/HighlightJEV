"""Freeze seven additional matches, then verify the unchanged REZE scorer on CPU."""
import argparse
import json
import math
import shutil
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from util import *

MEDIA=Path('/data/linyifei/videoarm-repro/svhighlights/videoarm/full_available_v4_20261009')
PRIOR=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_sparse7_8b_v1_1_2026-11-09')
NEW=('american_football_1','baseball_38','ice_hockey_10','race_15','rugby_21','soccer_40','volleyball_10')


def inventory_and_scope():
    gt_guard()
    ROOT.mkdir(exist_ok=False)
    binding=read(OLD/'binding.json')
    rows=[];counts=[]
    for p in sorted((MEDIA/'counts').glob('*.json')):
        counts.append(read(p))
    inventory=dict(at=now(),local_video_files=len(list((MEDIA/'media').glob('*.mp4'))),
        historical_count_audit=dict(Counter(c['status'] for c in counts)),
        audit_is_existing_receipt_not_new_decode_of_all270=True,
        by_sport={s:dict(Counter(c['status'] for c in counts if c['vid'].rsplit('_',1)[0]==s))
            for s in sorted({c['vid'].rsplit('_',1)[0] for c in counts})},
        missing_by_registration=dict(basketball=40,rugby=6,soccer=4))
    write(ROOT/'inventory.json',inventory,new=True)
    originals=binding['selected_ids']
    selected=[]
    for sport in sorted({v.rsplit('_',1)[0] for v in originals}):
        candidates=[v for v in binding['historical_paired_pool']
                    if v not in originals and v.rsplit('_',1)[0]==sport]
        selected.append(min(candidates,key=lambda v:hashlib.sha256(('42:'+v).encode()).hexdigest()))
    if tuple(selected)!=NEW:raise ValueError('Deterministic expansion changed')
    old_rows=[json.loads(line) for line in (OLD/'inference.jsonl').read_text().splitlines()]
    prior_sources={r['source_video_id'] for r in old_rows}
    inputs={str(OLD/'binding.json'):sha(OLD/'binding.json'),str(OLD/'inference.jsonl'):sha(OLD/'inference.jsonl'),
        str(PRIOR/'manifest.json'):sha(PRIOR/'manifest.json'),str(PRIOR/'complete.json'):sha(PRIOR/'complete.json')}
    for vid in NEW:
        rp=MEDIA/'media/receipts'/f'{vid}.json';cp=MEDIA/'counts'/f'{vid}.json'
        receipt=read(rp);count=read(cp);path=MEDIA/'media'/f'{vid}.mp4';stat=path.stat()
        if count['status']!='matched' or receipt['media_sha256']!=count['media_sha256']:
            raise ValueError('Source receipt mismatch: '+vid)
        if receipt['source_video_id'] in prior_sources:raise ValueError('Repeated source video')
        n=math.ceil(math.floor(receipt['duration_seconds'])/2)
        if n!=count['label_clip_count']:raise ValueError('Grid mismatch')
        rows.append(dict(vid=vid,sport=vid.rsplit('_',1)[0],
            query='Highlight of this '+vid.rsplit('_',1)[0]+' video.',duration=receipt['duration_seconds'],
            video_path=str(path),media_sha256=receipt['media_sha256'],media_size=stat.st_size,
            media_mtime_ns=stat.st_mtime_ns,n_clips=n,source_video_id=receipt['source_video_id']))
        inputs[str(rp)]=sha(rp);inputs[str(cp)]=sha(cp)
    if len({r['source_video_id'] for r in rows})!=7:raise ValueError('Duplicate new source')
    write(ROOT/'scope.json',dict(at=now(),original7=originals,additional7=list(NEW),
        all14=originals+list(NEW),selection_rule='Next lowest sha256(42:vid) per sport in fixed old development pool',
        baseline_model='Qwen3-VL-8B-Instruct, unchanged frozen candidate generator',
        experimental_model='Qwen3.8-27B, all fourteen videos',
        original8b_results_reused_for_comparison_only=True,inputs=inputs,
        labels_read=False,execution_authorized=True,authorization='User: modest expansion; then explicitly use 27B'),new=True)
    artifacts=ROOT/'baseline_artifacts';artifacts.mkdir()
    (artifacts/'inference.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    write(artifacts/'binding.json',dict(selected_ids=list(NEW),model_path=MODEL,model_revision=REVISION,
        labels_path_for_separate_evaluation=binding['labels_path_for_separate_evaluation'],
        labels_sha256=binding['labels_sha256'],official_evaluator_revision=binding['official_evaluator_revision'],
        source_pool_sha256=sha(OLD/'binding.json'),new_baseline_only=True),new=True)
    shutil.copy2(OLD/'model_verification.json',artifacts/'model_verification.json')
    print('scope frozen',list(NEW),flush=True)


def preflight():
    gt_guard()
    sys.path.insert(0,str(Path(__file__).parent/'reze'))
    from media import StreamVideo
    from shared import svh_scores
    from reze_backend import make_request
    import torch
    from transformers import AutoTokenizer
    from vllm.config import ModelConfig
    from vllm.multimodal import MULTIMODAL_REGISTRY
    torch.set_num_threads(2)
    rows=[json.loads(x) for x in (ROOT/'baseline_artifacts/inference.jsonl').read_text().splitlines()]
    def check_hash(row):
        if sha(row['video_path'])!=row['media_sha256']:raise ValueError('Media SHA mismatch')
        return row['vid']
    with ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(check_hash,rows))
    tokenizer=AutoTokenizer.from_pretrained(MODEL,local_files_only=True)
    config=ModelConfig(model=MODEL,dtype='bfloat16',max_model_len=4096,
        limit_mm_per_prompt={'image':0,'video':{'count':1,'num_frames':6,'width':1024,'height':768}},
        mm_processor_kwargs={'do_sample_frames':False,'do_resize':False,
            'size':{'shortest_edge':131072,'longest_edge':6*786432}},mm_processor_cache_gb=0)
    processor=MULTIMODAL_REGISTRY.create_processor(config,tokenizer=tokenizer)
    results=[]
    for row in rows:
        video=StreamVideo(row);probes=[]
        for index in sorted({0,len(video.segments)//2,len(video.segments)-1}):
            clips,trace=video.read(index,1);request=make_request(tokenizer,row['query'],clips[0])
            processed=processor.apply(request['prompt'],request['multi_modal_data'],request['mm_processor_kwargs'])
            ids=processed['prompt_token_ids']
            if len(ids)+1>4096:raise ValueError('Baseline native-video context overflow')
            probes.append(dict(index=index,trace=trace,prompt_tokens=len(ids),prompt_ids_sha256=digest(ids)))
        zero=svh_scores([0.]*len(video.segments),video.segments,row['duration'],row['n_clips'])
        results.append(dict(vid=row['vid'],windows=len(video.segments),description=video.describe(),
            checked_grid=len(zero),probes=probes))
        print('CPU baseline preflight',row['vid'],len(video.segments),flush=True)
    if sum(r['windows'] for r in results)>LIMITS['attempts']:raise ValueError('Baseline scope cap too small')
    previous=read(PRIOR/'cpu_preflight.json')
    for path,stat in previous['model_stats'].items():
        current=Path(path).stat()
        if current.st_size!=stat['size'] or current.st_mtime_ns!=stat['mtime_ns']:
            raise ValueError('8B model changed since recent full hash verification')
    write(ROOT/'cpu_preflight.json',dict(at=now(),videos=results,passed=True,
        requests=sum(r['windows'] for r in results),model_stats=previous['model_stats'],
        reused_model_checksum_receipt=str(PRIOR/'cpu_preflight.json'),model_checksum_receipt_sha256=sha(PRIOR/'cpu_preflight.json'),
        model_calls=0,gpu_seconds=0,label_values_read=False),new=True)


def freeze():
    pre=read(ROOT/'cpu_preflight.json');scope=read(ROOT/'scope.json')
    if not pre['passed'] or not read(ROOT/'cpu_tests.json')['passed'] or not read(ROOT/'cpu_27b_bridge.json')['passed']:raise ValueError('CPU checks required')
    dest=ROOT/'source_snapshot'
    shutil.copytree(Path(__file__).parent,dest,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
    inputs=dict(scope['inputs'])
    for p in [ROOT/'scope.json',ROOT/'inventory.json',ROOT/'cpu_preflight.json',ROOT/'cpu_tests.json',ROOT/'cpu_27b_bridge.json',ROOT/'protocol.md']:
        inputs[str(p)]=sha(p)
    for p in (ROOT/'baseline_artifacts').iterdir():inputs[str(p)]=sha(p)
    write(ROOT/'manifest.json',dict(at=now(),version='svhighlights_expand14_27b_v1',
        vids=scope['additional7'],limits=LIMITS,execution_authorized=True,
        sources={str(p.relative_to(dest)):sha(p) for p in dest.rglob('*') if p.is_file()},
        inputs=inputs,model_stats=pre['model_stats'],
        baseline_requests=pre['requests'],later_27b_requests=280,all14=scope['all14'],
        later_sparse_template_sha256=digest({str(p.relative_to(dest/'sparse_template')):sha(p)
            for p in (dest/'sparse_template').rglob('*') if p.is_file()})),new=True)
    print('baseline source freeze',sha(ROOT/'manifest.json'),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=('inventory_and_scope','preflight','freeze'))
    globals()[p.parse_args().stage]()
