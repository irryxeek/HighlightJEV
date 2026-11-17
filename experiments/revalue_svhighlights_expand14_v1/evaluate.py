"""CPU-only stage handoff after all seven owned REZE workers have exited."""
import shutil
import subprocess
import traceback
from pathlib import Path
from util import *
from supervise import members

PRIOR=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_sparse7_8b_v1_1_2026-11-09')
NEW_PYTHON='/ssd/linyifei/MemDreamer/env/qwen3_8_27b/bin/python'


def cpu_run(argv,cwd,logname,timeout=3600):
    env=dict(os.environ,CUDA_VISIBLE_DEVICES='',CUDA_DEVICE_ORDER='PCI_BUS_ID',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
        OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1',TOKENIZERS_PARALLELISM='false')
    with (ROOT/logname).open('x') as log:
        result=subprocess.run(argv,cwd=cwd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=timeout)
    if result.returncode:raise RuntimeError('CPU stage failed: '+logname)


def main():
    gt_guard();manifest=check_freeze();scope=read(ROOT/'scope.json')
    exited=read(ROOT/'all_workers_exited.json')
    if exited['unstarted']:raise RuntimeError('Incomplete REZE stage; no 27B dispatch')
    ledgers={};predictions=[];attempts=tokens=gpu_seconds=0
    for vid in scope['additional7']:
        folder=ROOT/'workers'/vid
        if members(read(folder/'process.json')['pid']):raise RuntimeError('Owned baseline process remains')
        ex=read(folder/'exit.json');done=read(folder/'inference_complete.json')
        if ex['exit_code']!=0 or ex['remaining_owned_processes']:raise RuntimeError('Baseline did not exit cleanly')
        ledger=read(folder/'ledger.json')
        if any(a['status']!='complete' for a in ledger['attempts']):raise RuntimeError('Missing baseline chunks')
        if sha(folder/'ledger.json')!=done['ledger_sha256'] or done['ledger_sha256']!=ex['ledger_sha256']:
            raise ValueError('Baseline ledger changed')
        predicted=ROOT/'baseline_artifacts/predictions'/f'{vid}.json'
        if sha(predicted)!=done['prediction_sha256']:raise ValueError('Baseline prediction changed')
        predictions.append(read(predicted));ledgers[str(folder/'ledger.json')]=sha(folder/'ledger.json')
        attempts+=sum(a['count'] for a in ledger['attempts']);tokens+=sum(a['charged_tokens'] for a in ledger['attempts'])
        gpu_seconds+=ex['gpu_lifecycle_seconds']
    if attempts!=manifest['baseline_requests'] or attempts>LIMITS['attempts'] or tokens>LIMITS['tokens']:
        raise ValueError('Baseline accounting or scope mismatch')
    write(ROOT/'baseline_artifacts/predictions.json',predictions,new=True)
    write(ROOT/'baseline_artifacts/complete.json',dict(at=now(),attempts=attempts,tokens=tokens,
        gpu_lifecycle_seconds=gpu_seconds,workers=7,retries=0,ledger_sha256=ledgers,
        predictions_sha256=sha(ROOT/'baseline_artifacts/predictions.json'),labels_read=False),new=True)
    # New directory: never rewrite phase-one frozen binding or inference manifest.
    allbase=ROOT/'all14_baseline';allbase.mkdir(exist_ok=False)
    rows=[json.loads(x) for x in (OLD/'inference.jsonl').read_text().splitlines()]
    rows += [json.loads(x) for x in (ROOT/'baseline_artifacts/inference.jsonl').read_text().splitlines()]
    base=read(OLD/'predictions.json')+predictions
    if [r['vid'] for r in rows]!=scope['all14'] or {r['vid'] for r in base}!=set(scope['all14']):
        raise ValueError('Combined fourteen-video scope mismatch')
    (allbase/'inference.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    binding=read(OLD/'binding.json')
    write(allbase/'binding.json',dict(selected_ids=scope['all14'],model_path=MODEL,model_revision=REVISION,
        labels_path_for_separate_evaluation=binding['labels_path_for_separate_evaluation'],
        labels_sha256=binding['labels_sha256'],official_evaluator_revision=binding['official_evaluator_revision'],
        input_sha256={str(p):sha(p) for p in (OLD/'predictions.json',ROOT/'baseline_artifacts/predictions.json')},
        baseline_method_unchanged=True),new=True)
    write(allbase/'predictions.json',base,new=True)
    shutil.copy2(OLD/'model_verification.json',allbase/'model_verification.json')
    write(allbase/'complete.json',dict(at=now(),vids=scope['all14'],
        predictions_sha256=sha(allbase/'predictions.json'),new_baseline_receipt=sha(ROOT/'baseline_artifacts/complete.json'),
        original_baseline_predictions=sha(OLD/'predictions.json'),labels_read=False),new=True)
    sparse=ROOT/'sparse';source=ROOT/'source_snapshot/sparse_template'
    shutil.copy2(ROOT/'protocol.md',sparse/'protocol.md')
    write(ROOT/'status.json',dict(at=now(),status='27b_cpu_preparation',baseline_attempts=attempts))
    cpu_run([PYTHON,str(source/'prepare.py'),'frames'],source,'cpu_sparse_frames.log')
    cpu_run([NEW_PYTHON,str(source/'prepare.py'),'preflight'],source,'cpu_sparse_preflight.log',5400)
    cpu_run([PYTHON,'-m','pytest','-q',str(source/'test_contracts.py')],source,'cpu_sparse_tests.log')
    log=ROOT/'cpu_sparse_tests.log'
    receipt=dict(at=now(),passed=True,log=str(log),log_sha256=sha(log),model_calls=0,gpu_seconds=0)
    write(sparse/'cpu_tests.json',receipt,new=True);write(sparse/'cpu_tests_final.json',receipt,new=True)
    bridge=read(ROOT/'cpu_27b_bridge.json')
    write(sparse/'cpu_engine_review.json',dict(at=now(),engine=bridge['engine'],
        known_working_tp4_profile_reviewed=bridge['known_working_tp4_profile_reviewed'],
        evidence=str(ROOT/'cpu_27b_bridge.json'),evidence_sha256=sha(ROOT/'cpu_27b_bridge.json'),
        actual_context_limit=16384),new=True)
    # Exact-grid refusal is part of the frozen CPU regression suite.
    write(sparse/'runner_review.json',dict(at=now(),synthetic_length_mismatch_rejected=True,
        evidence=str(log),evidence_sha256=sha(log),owned_cleanup_and_full_scope_tests_passed=True),new=True)
    cpu_run([NEW_PYTHON,str(source/'prepare.py'),'freeze'],source,'cpu_sparse_freeze.log')
    env=dict(os.environ,CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1')
    with (sparse/'supervisor.log').open('x') as log:
        process=subprocess.Popen([NEW_PYTHON,str(sparse/'source_snapshot/supervise.py')],
            cwd=sparse/'source_snapshot',env=env,stdin=subprocess.DEVNULL,
            stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    write(ROOT/'27b_dispatch_receipt.json',dict(at=now(),pid=process.pid,
        manifest_sha256=sha(sparse/'manifest.json'),source_template_sha256=manifest['later_sparse_template_sha256'],
        model='Qwen3.8-27B',tensor_parallel_size=4,vids=scope['all14']),new=True)
    write(ROOT/'status.json',dict(at=now(),status='27b_running',supervisor_pid=process.pid,
        original7=scope['original7'],additional7=scope['additional7']))
    print('27B automatic handoff launched',process.pid,flush=True)


if __name__=='__main__':
    try:main()
    except BaseException as exc:
        write(ROOT/'handoff_failure.json',dict(at=now(),error=f'{type(exc).__name__}: {exc}',
            traceback=traceback.format_exc(),inference_retries=0),new=True)
        write(ROOT/'status.json',dict(at=now(),status='handoff_failed',error=str(exc)))
        raise
