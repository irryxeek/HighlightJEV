"""Decode sparse CPU inputs, check contracts, then freeze all inference sources."""
import argparse
import hashlib
import importlib.metadata
import math
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps
from util import *
from core import candidates, order, prepare_request, select_body, build_pairs
from fact.fact_contract import fact_schema, assemble_facts, bound_choice_schema
from fact.contract import choice_schema
from fact.prompts import memory_prompt
from fact.memory_reader import read_facts
from verifier.contract import output_schema, mock_response, inspect
from verifier.prompts import prompt


def decode(item, scores):
    import decord
    path = Path(item['video_path'])
    stat = path.stat()
    if stat.st_size != item['media_size'] or stat.st_mtime_ns != item['media_mtime_ns']:
        raise ValueError('Media metadata drift: '+str(path))
    vid = item['vid']
    dest = ROOT/'inputs'/vid
    if (dest/'row.json').exists():
        row = read(dest/'row.json')
        if row['source_sha256'] != item['media_sha256'] or row['scores'] != scores:
            raise ValueError('Existing preparation differs')
        print('reuse CPU frames', vid, flush=True)
        return row
    # Full SHA audit runs before decoding; no trust in filename alone.
    if sha(path) != item['media_sha256']:
        raise ValueError('Media SHA256 differs: '+vid)
    n = item['n_clips']; duration = math.floor(item['duration'])
    if len(scores) != n or math.ceil(duration/2) != n:
        raise ValueError('Old score grid differs from dataset grid')
    pool = candidates(scores)
    vr = decord.VideoReader(str(path), ctx=decord.cpu(0), num_threads=2)
    timestamps = np.asarray(vr.get_frame_timestamp(np.arange(len(vr))))[:,0].astype(float)
    if not np.all(np.isfinite(timestamps)) or not np.all(np.diff(timestamps)>=0):
        raise ValueError('Nonmonotonic source timestamps')
    def index(target):
        k = int(np.searchsorted(timestamps, target))
        choices = [x for x in (k-1,k) if 0 <= x < len(timestamps)]
        return min(choices, key=lambda x:(abs(timestamps[x]-target),x))
    global_indices = [index((j+.5)*duration/64) for j in range(64)]
    centers, candidate_indices = {}, {}
    all_indices = set(global_indices)
    for c in pool:
        start,end = 2*c,min(2*(c+1),duration)
        centers[c] = index((start+end)/2)
        requests = [start+(end-start)*fraction for fraction in (.25,.5,.75)]
        requests += [max(0,start-1),min(duration-.01,end+1)]
        ids = sorted(set(index(t) for t in requests))
        if not start <= timestamps[centers[c]] < end:
            raise ValueError('Candidate center leaves its native clip')
        candidate_indices[str(c)] = ids
        all_indices.update(ids)
    ordered = sorted(all_indices)
    array = vr.get_batch(ordered).asnumpy()
    frames = []
    pos = {index:i for i,index in enumerate(ordered)}
    dest.mkdir(parents=True, exist_ok=True)
    for p,(idx,pixels) in enumerate(zip(ordered,array)):
        frame_path = dest/f'f{p:04d}.png'
        image = ImageOps.pad(Image.fromarray(pixels), SIZE, method=Image.Resampling.LANCZOS,
                             color=(0,0,0), centering=(.5,.5))
        image.save(frame_path)
        frames.append(dict(id=f'f{p:04d}', source_frame_index=idx, pts=float(timestamps[idx]),
            path=str(frame_path.relative_to(ROOT)),file_sha256=sha(frame_path),
            pixel_sha256=hashlib.sha256(np.asarray(image).tobytes()).hexdigest(),
            original_size=[int(pixels.shape[1]),int(pixels.shape[0])], size=list(SIZE)))
    global_positions = [pos[i] for i in global_indices]
    selection_positions = sorted(set(global_positions+[pos[i] for i in centers.values()]))
    if len(set(global_positions)) != 64 or len(selection_positions)>84:
        raise ValueError('Unexpected sparse sample counts')
    row = dict(vid=vid,query=item['query'],sport=item['sport'],duration=item['duration'],
        grid_duration=duration,clip_count=n,scores=scores,original_top5=order(scores)[:5],
        candidate_clips=pool,source_video_id=item['source_video_id'],
        source_path=str(path),source_sha256=item['media_sha256'],source_size=stat.st_size,
        source_mtime_ns=stat.st_mtime_ns,frames=frames,global_positions=global_positions,
        groups=[global_positions[i:i+8] for i in range(0,64,8)],
        selection_positions=selection_positions,choice_map={
            f'c{c:04d}_{frames[pos[centers[c]]]["id"]}':dict(clip_id=c,
                frame_id=frames[pos[centers[c]]]['id'],pts=frames[pos[centers[c]]]['pts'])
            for c in sorted(pool)},
        candidate_decode_indices=candidate_indices,
        sampling=dict(global_count=64,global_rule='floor(duration) bin midpoints; nearest actual PTS',
            memory_fps=64/duration,mean_gap_seconds=duration/64,local_candidate_frames=5,
            image_transform='aspect-preserving letterbox LANCZOS 384x224'))
    write(dest/'row.json',row,new=True)
    print('CPU frames complete',vid,len(frames),'selection',len(selection_positions),flush=True)
    return row


def frames():
    gt_guard()
    if (ROOT/'manifest.json').exists():
        raise RuntimeError('Already frozen; do not prepare again')
    ROOT.mkdir(parents=True,exist_ok=True)
    old_binding = read(OLD/'binding.json')
    items = [json.loads(x) for x in (OLD/'inference.jsonl').read_text().splitlines() if x]
    base = {r['vid']:r['pred_saliency_scores'] for r in read(OLD/'predictions.json')}
    if [r['vid'] for r in items] != old_binding['selected_ids'] or set(base)!=set(old_binding['selected_ids']):
        raise ValueError('Fixed fourteen-video scope changed')
    write(ROOT/'preparation_started.json',dict(at=now(),limits=LIMITS,
        execution_authorized=True,authorization='User: modest expansion to fourteen; use 27B; sparse long-video memory',
        inherited_budget=False,phase='CPU preparation; no model calls'),new=not (ROOT/'preparation_started.json').exists())
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(lambda item:decode(item,base[item['vid']]),items))
    write(ROOT/'input_receipt.json',dict(at=now(),vids=[r['vid'] for r in rows],
        rows={r['vid']:sha(ROOT/'inputs'/r['vid']/'row.json') for r in rows},
        parent={str(OLD/name):sha(OLD/name) for name in
            ('binding.json','inference.jsonl','predictions.json','complete.json','model_verification.json')},
        model_calls=0,gpu_seconds=0,gt_read=False),new=True)


def preflight():
    gt_guard()
    import torch
    import xgrammar
    from transformers import AutoProcessor
    torch.set_num_threads(2)
    processor = AutoProcessor.from_pretrained(MODEL,local_files_only=True)
    count = lambda s:len(processor.tokenizer.encode(s,add_special_tokens=False))
    compiler = xgrammar.GrammarCompiler(xgrammar.TokenizerInfo.from_huggingface(processor.tokenizer),
                                       max_threads=2)
    receipt = read(ROOT/'input_receipt.json')
    checks = []
    for vid in receipt['vids']:
        row = read(ROOT/'inputs'/vid/'row.json')
        fixture_records = []
        for g, positions in enumerate(row['groups']):
            meta = {row['frames'][p]['id']:{'pts':row['frames'][p]['pts']} for p in positions}
            schema = fact_schema(meta)
            compiler.compile_json_schema(schema)
            req = prepare_request(processor,row,positions,memory_prompt(row,g),schema,1024,
                                  'memory',f'{vid}__g{g:02d}')
            checks.append(dict(vid=vid,stage=req['stage'],prompt_tokens=req['prompt_tokens_cpu'],
                               output_cap=1024,images=len(positions),request_sha256=req['request_sha256']))
            write(ROOT/'inputs'/vid/'memory_requests'/f'g{g:02d}.json',req,new=True)
            fixture_records.append(dict(group_id=f'g{g:02d}',frame_meta=meta,
                parsed={'facts':[dict(frame_ids=[next(iter(meta))],event_family='CPU fixture',
                    text='Synthetic contract fixture; not a model observation.',visibility='clear',missing_evidence='')]},
                source_call='CPU-only synthetic fixture'))
        dummy = read_facts(assemble_facts(row,fixture_records),row['original_top5'],count,limit=1024)
        for arm in ('D','F'):
            view = dummy if arm=='F' else None
            schema = bound_choice_schema(row,dummy) if arm=='F' else choice_schema(row['choice_map'],())
            compiler.compile_json_schema(schema)
            req = prepare_request(processor,row,row['selection_positions'],select_body(row,arm,view),
                                  schema,1536,arm,vid+'__'+arm)
            # Runtime F may use the full fixed 1024-token reader; reserve that
            # amount above the empty-D prompt plus a conservative join margin.
            checks.append(dict(vid=vid,stage=arm,prompt_tokens=req['prompt_tokens_cpu'],
                worst_prompt_tokens=req['prompt_tokens_cpu']+1024
                    if arm=='F' else req['prompt_tokens_cpu'],output_cap=1536,
                images=len(row['selection_positions']),request_sha256=req['request_sha256']))
            if arm=='D':
                write(ROOT/'inputs'/vid/'D_request.json',req,new=True)
        pairs = build_pairs(row,order(row['scores']),None,dummy['bank']['facts'],count)
        for pair in pairs:
            for arm in ('C_verify','V_verify'):
                schema = output_schema(pair,arm)
                import jsonschema
                jsonschema.Draft202012Validator.check_schema(schema)
                if pair['rank']==0 and vid==receipt['vids'][0]: compiler.compile_json_schema(schema)
                body = prompt(pair,arm)
                req = prepare_request(processor,row,pair['positions'],body,schema,1536,arm,'CPU_FIXTURE')
                checks.append(dict(vid=vid,stage=arm,prompt_tokens=req['prompt_tokens_cpu'],
                    worst_prompt_tokens=req['prompt_tokens_cpu']+1024,output_cap=1536,
                    images=len(pair['positions']),schema_sha256=digest(schema)))
            if inspect(json.dumps(mock_response(pair)),pair,'V_verify')['status']!='complete':
                raise ValueError('Uncertainty fixture failed V15 contract')
        print('CPU context/schema checked',vid,flush=True)
    if any(c.get('worst_prompt_tokens',c['prompt_tokens'])+c['output_cap']>CONTEXT for c in checks):
        raise ValueError('Worst reserved CPU context exceeds fixed limit')
    audit_path=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_tvsum_dense_memory_10v_27b_v1_2026-11-06/model_verification.json')
    audit=read(audit_path); model_stats={}
    if audit['revision']!=REVISION or audit['model']!=MODEL: raise ValueError('Wrong 27B revision')
    for name, expected in audit['stats'].items():
        p=Path(MODEL)/name; stat=p.stat()
        if [stat.st_size,stat.st_mtime_ns]!=expected:
            raise ValueError('Model differs from existing checksum audit: '+name)
        model_stats[str(p)]=dict(size=stat.st_size,mtime_ns=stat.st_mtime_ns)
    write(ROOT/'cpu_preflight.json',dict(at=now(),checks=checks,model_stats=model_stats,
        model_audit_path=str(audit_path),model_audit_sha256=sha(audit_path),all_weights_rehashed_this_round=False,
        versions={n:importlib.metadata.version(n) for n in
            ('transformers','vllm','torch','xgrammar','numpy','Pillow')},
        limits=LIMITS,engine=ENGINE,gt_read=False,model_calls=0,gpu_seconds=0,
        fixtures_are_not_predictions=True,passed=True),new=True)


def freeze():
    if (ROOT/'manifest.json').exists(): raise RuntimeError('Already frozen')
    pre=read(ROOT/'cpu_preflight.json')
    tests=read(ROOT/'cpu_tests_final.json')
    engine_review=read(ROOT/'cpu_engine_review.json')
    runner_review=read(ROOT/'runner_review.json')
    if not pre['passed'] or not tests['passed']: raise ValueError('CPU checks required')
    if not runner_review['synthetic_length_mismatch_rejected']:
        raise ValueError('Evaluation adapter review required')
    if engine_review['engine'] != ENGINE or not engine_review['known_working_tp4_profile_reviewed']:
        raise ValueError('Final engine CPU capacity review required')
    source=Path(__file__).parent
    dest=ROOT/'source_snapshot'
    shutil.copytree(source,dest,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
    inputs={str(p):sha(p) for p in sorted((ROOT/'inputs').rglob('*')) if p.is_file()}
    inputs.update(read(ROOT/'input_receipt.json')['parent'])
    for p in (ROOT/'cpu_tests.json',ROOT/'cpu_tests_final.json',ROOT/'cpu_engine_review.json',ROOT/'runner_review.json',
              ROOT/'cpu_preflight.json',ROOT/'input_receipt.json',ROOT/'protocol.md'):
        inputs[str(p)]=sha(p)
    manifest=dict(at=now(),version='svhighlights_expand14_27b_sparse_v1',vids=read(ROOT/'input_receipt.json')['vids'],
        sources={str(p.relative_to(dest)):sha(p) for p in sorted(dest.rglob('*')) if p.is_file()},
        inputs=inputs,model_stats=pre['model_stats'],model_revision=REVISION,engine=ENGINE,limits=LIMITS,
        arms=['B0','D','F','F_C','F_V15'],execution_authorized=True,
        authorization='User explicitly selected 27B after authorizing fourteen-video expansion',
        budget_ownership='Independent SVHighlights fourteen-video 27B experiment; no transfers from previous ledgers',
        protocol_sha256=sha(ROOT/'protocol.md'),gt_read_before_freeze=False)
    write(ROOT/'manifest.json',manifest,new=True)
    write(ROOT/'ready.json',dict(at=now(),manifest_sha256=sha(ROOT/'manifest.json'),model_calls=0),new=True)
    print('SOURCE/INPUT FREEZE COMPLETE',sha(ROOT/'manifest.json'),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=('frames','preflight','freeze'))
    args=parser.parse_args();globals()[args.stage]()
