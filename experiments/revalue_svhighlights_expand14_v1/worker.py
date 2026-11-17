"""Unchanged REZE scoring for one new video; durable batches, no retries."""
import gc
import os
import sys
import time
import traceback
from pathlib import Path
from util import *


def main():
    gt_guard()
    vid=os.environ['SV_SPARSE_VID']; folder=ROOT/'workers'/vid
    launch=read(folder/'launch.json')
    if (os.environ.get('SV_SPARSE_RUN')!=str(ROOT)
        or os.environ.get('SV_SPARSE_NONCE')!=launch['nonce']
        or os.environ.get('CUDA_VISIBLE_DEVICES')!=str(launch['gpu_index'])
        or os.environ.get('CUDA_DEVICE_ORDER')!='PCI_BUS_ID'
        or os.getppid()!=launch['supervisor_pid'] or os.getsid(0)!=os.getpid()
        or sha(ROOT/'manifest.json')!=launch['manifest_sha256']):
        raise ValueError('Invalid owned baseline worker launch')
    check_freeze()
    from supervise import idle,numeric_device
    if numeric_device(launch['gpu_uuid'])!=launch['device_mapping'] or not idle(launch['gpu_uuid']):
        raise RuntimeError('GPU identity or idleness changed')
    import torch
    torch.set_num_threads(2)
    if torch.cuda.device_count()!=1:raise ValueError('Exactly one GPU required')
    actual='GPU-'+str(torch.cuda.get_device_properties(0).uuid).removeprefix('GPU-')
    if actual!=launch['gpu_uuid']:raise ValueError('Physical CUDA UUID mismatch')
    write(folder/'device.json',dict(at=now(),uuid=actual,verified=True),new=True)
    sys.path.insert(0,str(Path(__file__).parent/'reze'))
    from shared import validate_chunk,svh_scores
    from media import StreamVideo
    from reze_backend import make_engine,make_request,score_requests
    rows=[json.loads(x) for x in (ROOT/'baseline_artifacts/inference.jsonl').read_text().splitlines()]
    row=next(r for r in rows if r['vid']==vid)
    video=StreamVideo(row); windows=len(video.segments)
    frozen=next(r for r in read(ROOT/'cpu_preflight.json')['videos'] if r['vid']==vid)
    if digest(video.describe())!=digest(frozen['description']):raise ValueError('Decoded source timeline changed')
    binding_hash=sha(ROOT/'baseline_artifacts/binding.json')
    ledger=dict(at=now(),vid=vid,attempts=[],formal_window_limit=windows,retries=0,
                token_limit=windows*CONTEXT,request_unit='one native three-second window')
    write(folder/'ledger.json',ledger,new=True)
    write(folder/'status.json',dict(at=now(),status='loading_model'))
    engine,sampling,tokenizer,ids=make_engine(MODEL)
    if ids!={'Yes':9454,'No':2753}:raise ValueError('REZE answer vocabulary changed')
    records=[]
    for start in range(0,windows,16):
        if (ROOT/'stop_dispatch.json').exists():raise InterruptedError('Stop requested')
        if time.monotonic()>launch['deadline_monotonic']-90:raise TimeoutError('No time for another batch')
        clips,trace=video.read(start,16)
        requests=[make_request(tokenizer,row['query'],clip) for clip in clips]
        count=len(requests)
        attempt=dict(start=start,count=count,status='reserved',started_at=now(),
                     reserved_tokens=count*CONTEXT,charged_tokens=count*CONTEXT)
        ledger['attempts'].append(attempt);write(folder/'ledger.json',ledger)
        write(folder/'status.json',dict(at=now(),status='generating',completed=start,
              attempted=start+count,total=windows))
        try:
            batch,elapsed=score_requests(engine,sampling,requests,ids)
            if any(r['prompt_tokens']+1>CONTEXT for r in batch):raise ValueError('Runtime context bound changed')
            chunk=dict(binding_sha256=binding_hash,vid=vid,start=start,
                segments=[list(s) for s in video.segments[start:start+count]],records=batch,trace=trace,
                inference_seconds=elapsed,at=now())
            validate_chunk(chunk,binding_hash,row,start,video.segments[start:start+count])
            path=ROOT/'chunks'/vid/f'{start:06d}.json';write(path,chunk,new=True)
            attempt.update(status='complete',charged_tokens=sum(r['prompt_tokens']+1 for r in batch),
                chunk_sha256=sha(path),finished_at=now())
            records.extend(batch)
        except Exception as exc:
            attempt.update(status='runtime_error',error=f'{type(exc).__name__}: {exc}',finished_at=now())
            write(folder/'ledger.json',ledger)
            raise
        write(folder/'ledger.json',ledger)
        print(vid,start+count,'/',windows,'seconds',round(elapsed,2),flush=True)
        del clips,requests,batch
        gc.collect()
    scores=svh_scores([r['pyes'] for r in records],video.segments,row['duration'],row['n_clips'])
    pred_path=ROOT/'baseline_artifacts/predictions'/f'{vid}.json'
    write(pred_path,dict(vid=vid,pred_saliency_scores=scores),new=True)
    write(folder/'inference_complete.json',dict(at=now(),attempts=windows,
        tokens=sum(a['charged_tokens'] for a in ledger['attempts']),ledger_sha256=sha(folder/'ledger.json'),
        prediction_sha256=sha(pred_path)),new=True)
    write(folder/'status.json',dict(at=now(),status='inference_complete',completed=windows,total=windows))


if __name__=='__main__':
    try:main()
    except BaseException as exc:
        if os.environ.get('SV_SPARSE_VID'):
            write(ROOT/'workers'/os.environ['SV_SPARSE_VID']/'failure.json',
                dict(at=now(),error=f'{type(exc).__name__}: {exc}',traceback=traceback.format_exc()),new=True)
        raise
