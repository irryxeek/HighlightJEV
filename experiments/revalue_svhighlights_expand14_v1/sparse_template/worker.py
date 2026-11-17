"""One video / one TP=4 model lifetime, supervised and never retried."""
import copy
import gc
import json
import os
import sys
import time
import traceback
from util import *
from core import *


def main():
    gt_guard()
    vid = os.environ['SV_SPARSE_VID']
    folder = ROOT/'workers'/vid
    launch = read(folder/'launch.json')
    if (os.environ.get('SV_SPARSE_RUN') != str(ROOT)
        or os.environ.get('SV_SPARSE_NONCE') != launch['nonce']
        or os.environ.get('CUDA_VISIBLE_DEVICES') != ','.join(str(g['index']) for g in launch['gpus'])
        or os.environ.get('CUDA_DEVICE_ORDER') != 'PCI_BUS_ID'
        or os.getppid() != launch['supervisor_pid']
        or os.getsid(0) != os.getpid()
        or sha(ROOT/'manifest.json') != launch['manifest_sha256']):
        raise ValueError('Invalid owned-worker launch')
    check_freeze()
    write(folder/'started.json',dict(at=now(),pid=os.getpid()),new=True)
    from supervise import idle, numeric_device
    if [numeric_device(g['uuid']) for g in launch['gpus']]!=launch['gpus']:
        raise RuntimeError('Physical GPU mapping changed after launch')
    if not all(idle(g['uuid']) for g in launch['gpus']):
        raise RuntimeError('GPU became occupied before CUDA initialization')
    # Probe physical identity without initializing PyTorch CUDA before mp startup.
    import ctypes,uuid
    driver=ctypes.CDLL('libcuda.so.1')
    if driver.cuInit(0)!=0:raise RuntimeError('CUDA initialization failed')
    count_devices=ctypes.c_int()
    if driver.cuDeviceGetCount(ctypes.byref(count_devices))!=0 or count_devices.value!=4:
        raise ValueError('Exactly four GPUs required')
    actual=[]
    for ordinal in range(4):
        device=ctypes.c_int();raw=(ctypes.c_ubyte*16)()
        if driver.cuDeviceGet(ctypes.byref(device),ordinal)!=0 or driver.cuDeviceGetUuid_v2(ctypes.byref(raw),device)!=0:
            raise RuntimeError('CUDA UUID lookup failed')
        actual.append('GPU-'+str(uuid.UUID(bytes=bytes(raw))))
    if actual!=[g['uuid'] for g in launch['gpus']]:raise ValueError('Physical CUDA UUID mismatch')
    write(folder/'device.json',dict(at=now(),uuids=actual,verified=True),new=True)
    import torch
    torch.set_num_threads(4)
    from transformers import AutoProcessor
    from vllm import LLM, SamplingParams
    from vllm.sampling_params import StructuredOutputsParams
    from fact.fact_contract import assemble_facts, inspect_facts
    from fact.memory_reader import read_facts
    from verifier.contract import output_schema, inspect as inspect_verifier
    from verifier.prompts import prompt as verifier_prompt
    processor=AutoProcessor.from_pretrained(MODEL,local_files_only=True)
    count=lambda s:len(processor.tokenizer.encode(s,add_special_tokens=False))
    row=read(ROOT/'inputs'/vid/'row.json')
    ledger=dict(at=now(),vid=vid,attempts=[],limit=20,token_limit=20*CONTEXT,retries=0)
    write(folder/'ledger.json',ledger,new=True)
    write(folder/'status.json',dict(at=now(),status='loading_model'))
    engine=LLM(**ENGINE)

    def call(request, inspect_output):
        if time.monotonic() > launch['deadline_monotonic']-60:
            raise TimeoutError('Insufficient lifecycle time for another request')
        if (ROOT/'stop_dispatch.json').exists():
            raise InterruptedError('Stop requested')
        request_id=request['request_id']
        record_path=folder/'records'/(request_id+'.json')
        if record_path.exists() or any(a['request_id']==request_id for a in ledger['attempts']):
            raise ValueError('Never repeat an attempted request')
        if len(ledger['attempts'])>=20:
            raise ValueError('Frozen per-video scope exhausted')
        image_list=load_images(row,request['positions'])
        model_input=dict(prompt=request['rendered_prompt'],multi_modal_data={'image':image_list},
                         mm_processor_kwargs={'do_resize':False})
        processed=processor(text=[request['rendered_prompt']],images=image_list,do_resize=False,return_tensors='pt')
        ids=processed['input_ids'][0].tolist()
        if processed['image_grid_thw'].tolist()!=request['image_grid_thw'] or hashlib.sha256(processed['pixel_values'].contiguous().numpy().tobytes()).hexdigest()!=request['processor_pixels_sha256']:
            raise ValueError('Processed pixels changed before model dispatch')
        if len(ids)!=request['prompt_tokens_cpu'] or digest(ids)!=request['prompt_ids_sha256']:
            raise ValueError('CPU/runtime input token mismatch; no generation dispatched')
        reservation=len(ids)+request['output_cap']
        if reservation>CONTEXT or sum(a['charged_tokens'] for a in ledger['attempts'])+reservation>20*CONTEXT:
            raise ValueError('Frozen absolute token bound exceeded')
        write(folder/'requests'/(request_id+'.json'),request,new=True)
        attempt=dict(request_id=request_id,stage=request['stage'],started_at=now(),
            request_sha256=request['request_sha256'],status='reserved',
            reserved_tokens=reservation,charged_tokens=reservation)
        ledger['attempts'].append(attempt)
        write(folder/'ledger.json',ledger)
        write(folder/'status.json',dict(at=now(),status='generating',request_id=request_id,
            attempted=len(ledger['attempts'])))
        start=time.monotonic()
        record=dict(request_id=request_id,vid=vid,stage=request['stage'],started_at=now(),
            request_sha256=request['request_sha256'])
        try:
            result=engine.generate([model_input],SamplingParams(temperature=0,top_p=1,top_k=-1,
                seed=0,max_tokens=request['output_cap'],
                structured_outputs=StructuredOutputsParams(json=request['schema'])),use_tqdm=False)
            if len(result)!=1 or len(result[0].outputs)!=1:
                raise ValueError('Expected one unary prediction')
            output=result[0]; answer=output.outputs[0]
            record.update(raw_text=answer.text,prompt_tokens=len(output.prompt_token_ids),
                output_tokens=len(answer.token_ids),finish_reason=answer.finish_reason)
            if digest(output.prompt_token_ids)!=request['prompt_ids_sha256'] or len(answer.token_ids)>request['output_cap']:
                raise ValueError('Actual token contract differs')
            attempt['charged_tokens']=record['prompt_tokens']+record['output_tokens']
            record.update(inspect_output(answer.text))
            if answer.finish_reason=='length':
                record.update(status='invalid',parsed=None,error='Output cap reached; retain raw response')
        except Exception as exc:
            record.update(status='runtime_error',error=f'{type(exc).__name__}: {exc}')
        record.update(finished_at=now(),inference_seconds=time.monotonic()-start)
        record['technical_status']=record['status']
        write(record_path,record,new=True)
        attempt.update(status=record['status'],record_sha256=sha(record_path),finished_at=record['finished_at'])
        write(folder/'ledger.json',ledger)
        print(len(ledger['attempts']),request_id,record['status'],flush=True)
        del image_list, model_input, processed
        gc.collect()
        if record['status']=='runtime_error':
            raise RuntimeError('Runtime failure: no retry for this video')
        return record

    facts=[]
    for g in range(8):
        req=read(ROOT/'inputs'/vid/'memory_requests'/f'g{g:02d}.json')
        frame_meta={row['frames'][p]['id']:{'pts':row['frames'][p]['pts']} for p in row['groups'][g]}
        result=call(req,lambda raw,m=frame_meta:inspect_facts(raw,m))
        if result['status']=='complete':
            facts.append(dict(group_id=f'g{g:02d}',frame_meta=frame_meta,
                parsed=result['parsed'],source_call=result['request_id']))
    views=None
    if len(facts)==8:
        try:
            views=read_facts(assemble_facts(row,facts),row['original_top5'],count,limit=1024)
            write(folder/'fact_memory.json',views,new=True)
        except (ValueError,KeyError) as exc:
            write(folder/'memory_dependency_failure.json',dict(at=now(),error=str(exc)),new=True)
    else:
        write(folder/'memory_dependency_failure.json',dict(at=now(),valid_groups=len(facts),expected=8),new=True)
    select_records={}
    arms=('D','F') if stable_bit(vid+'_selector')==0 else ('F','D')
    for arm in arms:
        if arm=='F' and views is None:
            continue
        if arm=='D':
            req=read(ROOT/'inputs'/vid/'D_request.json')
            inspector=lambda raw:inspect_choices(raw,row['choice_map'],row['clip_count'],())
        else:
            req=prepare_request(processor,row,row['selection_positions'],select_body(row,arm,views),
                bound_choice_schema(row,views),1536,arm,vid+'__F')
            inspector=lambda raw:inspect_bound_choices(raw,row,views)
        select_records[arm]=call(req,inspector)
    f_record=select_records.get('F')
    if f_record and f_record['status']=='complete':
        ranking=intended_order(row['scores'],f_record['parsed']['groups'])
        pairs=build_pairs(row,ranking,f_record,views['bank']['facts'],count)
        write(folder/'pairs.json',pairs,new=True)
        for pair in pairs:
            arms=('C_verify','V_verify') if stable_bit(pair['pair_id']+'_arms')==0 else ('V_verify','C_verify')
            for arm in arms:
                req=prepare_request(processor,row,pair['positions'],verifier_prompt(pair,arm),
                    output_schema(pair,arm),1536,arm,pair['pair_id']+'__'+arm)
                req['pair_sha256']=digest(pair)
                req['request_sha256']=digest({k:v for k,v in req.items() if k!='request_sha256'})
                call(req,lambda raw,p=pair,a=arm:inspect_verifier(raw,p,a))
    else:
        write(folder/'verifier_dependency_failure.json',dict(at=now(),
            reason='F unavailable or invalid: preserve B0; do not invent F-dependent pairs'),new=True)
    write(folder/'inference_complete.json',dict(at=now(),attempts=len(ledger['attempts']),
        ledger_sha256=sha(folder/'ledger.json'),tokens=sum(a['charged_tokens'] for a in ledger['attempts'])),new=True)
    write(folder/'status.json',dict(at=now(),status='inference_complete',attempts=len(ledger['attempts'])))


if __name__=='__mp_main__':gt_guard()


if __name__=='__main__':
    try:
        main()
    except BaseException as exc:
        if os.environ.get('SV_SPARSE_VID'):
            write(ROOT/'workers'/os.environ['SV_SPARSE_VID']/'failure.json',
                  dict(at=now(),error=f'{type(exc).__name__}: {exc}',traceback=traceback.format_exc()),new=True)
        raise
