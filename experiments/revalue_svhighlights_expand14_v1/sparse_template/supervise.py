"""One four-GPU TP=4 model worker per video; owned cleanup only."""
import fcntl
import os
import secrets
import signal
import subprocess
import time
from pathlib import Path
from util import *


def identity(pid):
    path=Path(f'/proc/{pid}')
    try:
        f=(path/'stat').read_text().rsplit(')',1)[1].split()
        if f[0]=='Z': return None
        return dict(pid=pid,uid=path.stat().st_uid,ppid=int(f[1]),pgid=int(f[2]),sid=int(f[3]),start_ticks=int(f[19]))
    except (FileNotFoundError,ProcessLookupError,PermissionError): return None


def members(pgid):
    found=[]
    for path in Path('/proc').glob('[0-9]*'):
        item=identity(int(path.name))
        if item and item['pgid']==pgid:
            found.append(item)
    return found


def register(job):
    for info in members(job['process'].pid):
        pid=info['pid'];known=job['known'].get(pid)
        if known and known==info: continue
        if info['uid']!=os.getuid() or info['sid']!=job['process'].pid:
            raise RuntimeError('Process ownership mismatch')
        try:
            env=Path(f'/proc/{pid}/environ').read_bytes().split(b'\0')
            matches=(f'SV_SPARSE_NONCE={job["nonce"]}'.encode() in env
                     and f'SV_SPARSE_RUN={ROOT}'.encode() in env)
        except (FileNotFoundError,ProcessLookupError,PermissionError):
            matches=False
        parent=info['ppid'];seen=set()
        while not matches and parent not in seen:
            seen.add(parent);p=identity(parent)
            if not p or p['uid']!=os.getuid() or p['sid']!=job['process'].pid: break
            if parent==job['process'].pid and p==job['known'].get(parent): matches=True;break
            parent=p['ppid']
        if not matches:
            if identity(pid) is None: continue
            raise RuntimeError('Cannot verify owned descendant; no signal')
        job['known'][pid]=info


def cleanup(job):
    for sig,seconds in ((signal.SIGTERM,10),(signal.SIGKILL,5)):
        current=members(job['process'].pid)
        if not current:return []
        register(job)
        for info in sorted(current,key=lambda x:x['pid']==job['process'].pid):
            pid=info['pid']
            if identity(pid)==job['known'].get(pid):
                try:os.kill(pid,sig)
                except ProcessLookupError:pass
        end=time.monotonic()+seconds
        while members(job['process'].pid) and time.monotonic()<end:time.sleep(.2)
    return members(job['process'].pid)


def idle(uuid):
    import pynvml as nv
    nv.nvmlInit()
    try:
        h=nv.nvmlDeviceGetHandleByUUID(uuid)
        mem=nv.nvmlDeviceGetMemoryInfo(h)
        util=nv.nvmlDeviceGetUtilizationRates(h)
        processes=nv.nvmlDeviceGetComputeRunningProcesses(h)
        return mem.used<512*1024**2 and util.gpu<5 and not processes
    finally:nv.nvmlShutdown()


def numeric_device(uuid):
    """vLLM 0.12 accepts integer masks; verify NVML equals PCI-order CUDA."""
    raw=subprocess.check_output(['nvidia-smi','--query-gpu=index,uuid,pci.bus_id',
        '--format=csv,noheader,nounits'],text=True,timeout=5)
    rows=[[s.strip() for s in line.split(',')] for line in raw.splitlines() if line.strip()]
    if not rows or any(len(r)!=3 for r in rows):raise ValueError('Incomplete GPU inventory')
    if [int(r[0]) for r in sorted(rows,key=lambda r:r[2].lower())]!=list(range(len(rows))):
        raise ValueError('NVML/PCI-order CUDA mapping is ambiguous')
    matches=[r for r in rows if r[1]==uuid]
    if len(matches)!=1:raise ValueError('GPU UUID is not unique in inventory')
    return dict(index=int(matches[0][0]),uuid=uuid,pci_bus_id=matches[0][2],
                mapping='verified_nvml_index_equals_pci_order')


def launch(vid,unused_uuid=None):
    leases=[]
    for card in GPUS:
        lease=(Path('/tmp')/f'revalue_sparse_{card}.lock').open('a+')
        try:fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            lease.close()
            for held in leases:held.close()
            return None
        leases.append(lease)
    if not all(idle(card) for card in GPUS):
        for lease in leases:lease.close()
        return None
    devices=[numeric_device(card) for card in GPUS]
    folder=ROOT/'workers'/vid
    folder.mkdir(parents=True,exist_ok=False)
    nonce=secrets.token_hex(16);started=time.monotonic()
    launch_info=dict(at=now(),vid=vid,gpus=devices,nonce=nonce,supervisor_pid=os.getpid(),
        manifest_sha256=sha(ROOT/'manifest.json'),started_monotonic=started,
        deadline_monotonic=started+LIMITS['worker_seconds']-LIMITS['cleanup_reserve_seconds_per_worker'])
    write(folder/'launch.json',launch_info,new=True)
    env=dict(os.environ,CUDA_VISIBLE_DEVICES=','.join(str(g['index']) for g in devices),
        CUDA_DEVICE_ORDER='PCI_BUS_ID',SV_SPARSE_RUN=str(ROOT),SV_SPARSE_VID=vid,SV_SPARSE_NONCE=nonce,
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',
        HF_HUB_DISABLE_TELEMETRY='1',VLLM_NO_USAGE_STATS='1',WANDB_MODE='disabled',
        OMP_NUM_THREADS='4',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='2',NUMEXPR_MAX_THREADS='2',
        VLLM_WORKER_MULTIPROC_METHOD='spawn')
    env.pop('VLLM_PP_LAYER_PARTITION',None)
    log=(folder/'worker.log').open('x')
    try:
        process=subprocess.Popen([PYTHON,str(ROOT/'source_snapshot/worker.py')],
            cwd=ROOT/'source_snapshot',env=env,stdin=subprocess.DEVNULL,
            stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
    except BaseException:
        log.close()
        for lease in leases:lease.close()
        raise
    info=identity(process.pid)
    job=dict(vid=vid,uuid=','.join(GPUS),process=process,nonce=nonce,start=started,log=log,leases=leases,
        known={process.pid:info} if info else {})
    write(folder/'process.json',dict(at=now(),pid=process.pid,identity=info),new=True)
    print('launched TP4',vid,process.pid,flush=True)
    return job


def finish(job,reason):
    remainder=cleanup(job)
    code=job['process'].wait(timeout=10)
    elapsed=time.monotonic()-job['start']
    folder=ROOT/'workers'/job['vid']
    receipt=dict(at=now(),vid=job['vid'],gpu_uuid=job['uuid'],exit_code=code,reason=reason,
        gpu_lifecycle_seconds=elapsed*4,worker_wall_seconds=elapsed,physical_gpu_count=4,remaining_owned_processes=remainder,
        owned_identities=list(job['known'].values()),
        lifecycle_limit_seconds=LIMITS['worker_seconds'],within_lifecycle_limit=elapsed<=LIMITS['worker_seconds']+2,
        ledger_sha256=sha(folder/'ledger.json') if (folder/'ledger.json').exists() else None)
    write(folder/'exit.json',receipt,new=True)
    write(folder/'status.json',dict(at=now(),status='exited',exit_code=code,reason=reason))
    job['log'].close()
    for lease in job['leases']:lease.close()
    if remainder:raise RuntimeError('Owned process cleanup incomplete; no new worker')
    print('exited',job['vid'],code,round(elapsed,2),reason,flush=True)


def main():
    manifest=check_freeze()
    if not manifest['execution_authorized']:raise PermissionError('Experiment not authorized')
    write(ROOT/'dispatch_started.json',dict(at=now(),pid=os.getpid(),identity=identity(os.getpid()),
        manifest_sha256=sha(ROOT/'manifest.json'),limits=LIMITS),new=True)
    pending=list(manifest['vids']);active=[];finished=[];halt_dispatch=False
    last_dispatch=time.monotonic()
    def interrupted(sig,frame):raise InterruptedError(f'Supervisor signal {sig}')
    signal.signal(signal.SIGTERM,interrupted);signal.signal(signal.SIGINT,interrupted)
    try:
        while pending or active:
            if (ROOT/'stop_dispatch.json').exists():raise InterruptedError('Stop requested')
            for job in active[:]:
                register(job)
                folder=ROOT/'workers'/job['vid']
                reason=None
                if job['process'].poll() is not None:reason='worker_exit'
                elif (folder/'failure.json').exists():reason='declared_failure'
                elif time.monotonic()>=job['start']+LIMITS['worker_seconds']-15:reason='lifecycle_limit'
                if reason:
                    finish(job,reason);active.remove(job);finished.append(job['vid'])
                    if read(folder/'exit.json')['exit_code']!=0:
                        halt_dispatch=True
                        write(ROOT/'dispatch_halted.json',dict(at=now(),vid=job['vid'],
                            reason='Technical worker failure; preserve pending videos without new workers'))
                else:
                    write(folder/'owned_process_identities.json',dict(at=now(),identities=list(job['known'].values())))
            if not halt_dispatch and pending and not active:
                job=launch(pending[0])
                if job:
                    pending.pop(0);active.append(job);last_dispatch=time.monotonic()
            if pending and not active and time.monotonic()-last_dispatch>LIMITS['dispatch_wait_seconds']:
                break
            if halt_dispatch and not active:break
            write(ROOT/'status.json',dict(at=now(),status='running',pending=pending,
                active=[dict(vid=j['vid'],uuid=j['uuid'],pid=j['process'].pid,
                    elapsed_seconds=time.monotonic()-j['start']) for j in active],finished=finished))
            time.sleep(2)
    except BaseException as exc:
        write(ROOT/'supervisor_failure.json',dict(at=now(),error=f'{type(exc).__name__}: {exc}'),new=True)
        for job in active[:]:
            finish(job,'supervisor_interrupted');active.remove(job);finished.append(job['vid'])
    write(ROOT/'all_workers_exited.json',dict(at=now(),finished=finished,unstarted=pending,
        owned_processes_remaining=[],manifest_sha256=sha(ROOT/'manifest.json')),new=True)
    env=dict(os.environ,CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='1')
    result=subprocess.run([EVAL_PYTHON,str(ROOT/'source_snapshot/evaluate.py')],env=env,
                          cwd=ROOT/'source_snapshot',timeout=600)
    if result.returncode:raise RuntimeError('CPU evaluation failed; no inference retries')


if __name__=='__main__':main()
