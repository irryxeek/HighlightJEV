"""Read-only adapters for the completed November TVSum comparisons.

No evaluators or model runtimes are imported: metrics, ranks and decisions are
the values committed by each original experiment and the CPU metric supplement.
"""
from __future__ import annotations

import io
import json
import math
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from .tvsum_trace_viewer import ARTIFACT_ROOT, TVSumTraceStore, checked, digest, read

PROJECT = Path(__file__).resolve().parents[2]
SUPPLEMENT = PROJECT / "comparisons/tvsum_map15_map50_2026-11-10"
if not SUPPLEMENT.exists():
    SUPPLEMENT = PROJECT / "docs/artifacts/revalue_tvsum_map15_map50_2026-11-10"
MEMORY = "revalue_tvsum_fact_local_40v_27b_v1_2026-11-07"
VERIFIER = "revalue_tvsum_value15_consistency40_27b_v2_2026-11-09"
SCORING = "revalue_generic_highlight_tvsum_full50_8b27b_v1_2026-11-10"
PROFILES = [
    dict(id="scoring50", label="11/10 · 全50视频 · 8B / 27B 窗口评分", date="2026-11-10", model="Qwen3-VL-8B / Qwen3.8-27B", default_scope="full50", left="REZE_8B", right="revised_27B"),
    dict(id="verifier40", label="11/09 · 固定40视频 · 普通核验 / V15", date="2026-11-09", model="Qwen3.8-27B", default_scope="fixed40", left="F_local", right="F_V15verify"),
    dict(id="memory40", label="11/07 · 固定40视频 · 1fps事实 / 价值记忆", date="2026-11-07", model="Qwen3.8-27B", default_scope="fixed40", left="D_1fps", right="F_local"),
    dict(id="legacy", label="11/06 · 历史稀疏记忆读取对照", date="2026-11-06", model="Qwen3.8-27B", default_scope="new40", left="B0", right="F_read"),
]
LABELS = {"B0":"REZE B0 · 8B", "D_1fps":"D · 1fps无文字记忆", "F":"旧F · 事实记忆", "FV":"旧FV · 事实＋价值",
          "FV_read":"FV-read · 价值读取修复", "F_local":"F-local · 事实保真与时间绑定", "FV_local":"FV-local · 事实＋价值",
          "F_Cverify":"F＋普通核验", "F_V15old":"F＋旧V15", "F_V15verify":"F＋修复V15",
          "REZE_8B":"REZE · 8B", "context_8B":"背景评分 · 8B", "revised_8B":"新价值规则 · 8B",
          "context_27B":"背景评分 · 27B", "revised_27B":"新价值规则 · 27B"}
COLORS = ["#738393", "#406ca8", "#9c6b3c", "#197c71", "#9b5b91", "#b46b42", "#597fa2"]


class TVSumExperiments:
    def __init__(self, root=ARTIFACT_ROOT, supplement=SUPPLEMENT):
        self.root, self.supplement = Path(root), Path(supplement)
        self._stores, self._lock = {}, threading.RLock()
        self._annotations = None

    def catalog(self):
        return dict(default="scoring50", experiments=PROFILES, readonly=True, new_experiment_calls=0)

    def get(self, profile):
        if profile not in {p["id"] for p in PROFILES}: raise KeyError(profile)
        with self._lock:
            if profile not in self._stores:
                self._stores[profile] = (TVSumTraceStore(self.root) if profile=="legacy" else
                                        LatestExperiment(profile, self.root, self.supplement))
            return self._stores[profile]

    def ground_truth(self, profile, vid):
        from .tvsum_annotations import annotation_reference
        store=self.get(profile)
        rows=store.by_id if profile=='legacy' else store.rows
        row=rows[vid]
        with self._lock:
            if self._annotations is None:
                receipt=read(self.supplement/'completion_receipt.json')
                source=checked(self.supplement/'source_manifest.json',receipt['source_manifest_sha256'])
                path=source['label_path'];expected=source['sha256'][path]
                self._annotations=(checked(path,expected),path,expected)
        labels,path,expected=self._annotations
        annotation=labels[vid]
        if len(annotation['anno'])!=row['clip_count']:raise ValueError('GT and prediction grids differ')
        return annotation_reference(vid,row['duration'],annotation['anno'],dict(
            path=path,sha256=expected,title=annotation.get('title',''),domain=annotation.get('domain',''),
            dataset_url='https://github.com/yalesong/tvsum',
            annotation_release='UMT作者发布的TVSum 2秒HD标注；与当前实验评价相同',
            annotations_url='https://huggingface.co/yeliudev/UMT/resolve/main/datasets/tvsum-ec05ad4e.zip'))


class LatestExperiment:
    def __init__(self, profile, root, supplement):
        self.profile = next(p for p in PROFILES if p["id"]==profile)
        self.root, self.supplement = Path(root), Path(supplement)
        receipt = read(self.supplement/"completion_receipt.json")
        result_hashes=[h for p,h in receipt["output_sha256"].items() if Path(p).name=="results.json"]
        if len(result_hashes)!=1:raise ValueError("Supplement result hash is ambiguous")
        self.result = checked(self.supplement/"results.json", result_hashes[0])
        self.source = checked(self.supplement/"source_manifest.json", receipt["source_manifest_sha256"])
        self.hashes = dict(self.source["sha256"])
        self.rows, self.stages, self.stage_rows, self._stage_data = {}, {}, {}, {}
        self._media_lock, self._media_verified = threading.RLock(), {}
        self.image = lru_cache(maxsize=96)(self._image)
        self._case = lru_cache(maxsize=12)(self._case_impl)
        family = {"memory40":"memory", "verifier40":"verifier", "scoring50":"scoring50"}[profile]
        self.family = family
        self.export = {"memory":"native", "verifier":"slot_rank", "scoring50":"native"}[family]
        self.scopes = self.source["scopes"][family]
        self.scope_ids = self.scopes.get("full50", self.scopes.get("fixed40"))
        self.metrics = self.result["per_video"][family][self.export]
        if family=="scoring50": self._load_scoring()
        else: self._load_memory_verifier()
        if family=="scoring50":self.old_metrics=self.load(self.root/SCORING/"all_models_report_v2/report.json")["per_video"]
        elif family=="memory":self.old_metrics=self.load(self.root/MEMORY/"evaluation.json")["metrics"]["native"]["per_video"]
        else:self.old_metrics=self.load(self.root/VERIFIER/"evaluation.json")["final_selection"]["per_video"]["slot_rank"]
        if set(self.rows)!=set(self.scope_ids): raise ValueError("Latest TVSum video denominator differs")
        for arm, by_vid in self.scores.items():
            if set(by_vid)!=set(self.scope_ids) or set(self.metrics[arm])!=set(self.scope_ids):
                raise ValueError("Latest TVSum method denominator differs")
            for vid, scores in by_vid.items():
                if len(scores)!=self.rows[vid]["clip_count"] or not all(math.isfinite(v) for v in scores):
                    raise ValueError("Invalid frozen score curve")
        self.methods=[dict(id=a,label=LABELS[a],color=COLORS[i%len(COLORS)],description=self.description)
                      for i,a in enumerate(self.scores)]

    def load(self, path, expected=None):
        path=Path(path)
        if expected: self.hashes[str(path)]=expected
        if str(path) not in self.hashes: raise ValueError("Unbound artifact: "+str(path))
        return checked(path,self.hashes[str(path)])

    def stage(self, path, expected_manifest=None):
        path=Path(path)
        if path in self._stage_data:return self._stage_data[path]
        manifest=self.load(path/"manifest.json",expected_manifest)
        for name,h in manifest.get("input_sha256",{}).items():self.hashes[str(path/name)]=h
        for name,h in manifest.get("extra_input_sha256",{}).items():self.hashes[str(path/name)]=h
        if "rows_sha256" in manifest:self.hashes[str(path/"rows.json")]=manifest["rows_sha256"]
        self.hashes.update(manifest.get("upstream_sha256",{}))
        if (path/"complete.json").exists():
            done=self.load(path/"complete.json")
            self.hashes.update(done.get("output_sha256",{}))
            if done.get("ledger_sha256"):self.hashes[str(path/"ledger.json")]=done["ledger_sha256"]
        data=dict(manifest=manifest,rows=self.load(path/"rows.json"))
        if (path/"ledger.json").exists():data["ledger"]={a["key"]:a for a in self.load(path/"ledger.json")["attempts"]}
        self._stage_data[path]=data
        return data

    def _load_memory_verifier(self):
        folder=self.root/(MEMORY if self.family=="memory" else VERIFIER)
        done=self.load(folder/"complete.json")
        self.hashes.update(done.get("output_sha256",{}))
        self.hashes.update(self.load(folder/"evaluation_input_hashes.json"))
        plan=self.load(folder/"campaign_plan.json")
        self.scores=self.load(folder/("predictions.json" if self.family=="memory" else "clip_predictions.json"))[self.export]
        for name in plan["stage_names"]:
            stage=folder/name
            data=self.stage(stage)
            for row in data["rows"]:
                self.rows[row["vid"]]=row;self.stages[row["vid"]]=stage
        if self.family=="verifier":
            self.predictions=self.load(folder/"predictions.json")
            self.replacements=self.load(folder/"replacement_traces.json")
            self.description="F-local固定五对候选的保守替换；原slot-rank导出；invalid/弃判保留F。"
        else:self.description="1fps观察、固定旧候选域、最多提升五个建议；原native导出，仍依赖REZE初始化。"

    def _load_scoring(self):
        folder=self.root/SCORING;report=folder/"all_models_report_v2"
        self.merge=self.load(report/"merge_freeze.json")
        raw=self.load(report/"merged_predictions.json")
        self.scores={a:{v:r["scores_2s"] for v,r in values.items()} for a,values in raw.items()}
        self.raw_predictions=raw
        rows=self.load(folder/"rows50.json",self.merge["rows50_sha256"])
        binding=self.merge["sources"]["27B"]
        self.common_stage=Path(binding["root"])
        data=self.stage(self.common_stage,binding["manifest_sha256"])
        self.cache=self.load(self.common_stage/"cache_index.json")
        self.backgrounds=self.load(self.common_stage/"backgrounds.json")
        for row in rows:
            vid=row["vid"]
            self.rows[vid]=dict(row,media_path=row["video_path"],clip_count=len(self.scores["REZE_8B"][vid]),
                               query="Highlight of this video.",frames=[],global_positions=[],original_top5=[])
        self.description="3秒窗口、2fps、Yes/No概率，覆盖整片；背景/新价值规则两条件。REZE为8B对照，无同轮27B REZE。"

    def index(self):
        scopes=[]
        for key, vids in self.scopes.items():
            summary={}
            for arm in self.scores:
                match=next(r for r in self.result["summary"] if r["family"]==self.family and r["export"]==self.export and r["scope"]==key and r["arm"]==arm)
                summary[arm]=dict(count=len(vids),denominator=len(vids),map=match["Top5_mAP"],mAP15=match["primary_mAP15"],mAP50=match["primary_mAP50"])
            scopes.append(dict(id=key,label=f"{len(vids)}视频 · {key} · 开发结果",count=len(vids),video_ids=vids,metrics=summary))
        cases=[]
        for vid in self.scope_ids:
            row=self.rows[vid]
            cases.append(dict(vid=vid,query=row["query"],duration=row["duration"],scope="new40" if vid in self.scopes.get("new40",self.scope_ids) else "val10",
                metrics={a:self.metrics[a][vid]["Top5_AP"] for a in self.scores},
                extended_metrics={a:self.metrics[a][vid]["primary"] for a in self.scores}))
        return dict(dataset="TVSum",model=self.profile["model"],readonly=True,new_experiment_calls=0,
                    methods=self.methods,scopes=scopes,cases=cases,experiment=self.profile,description=self.description,
                    metric_note="Top-5沿用UMT；mAP15/50为2秒网格、20人GT均值取最高15%/50%的完整AP补充诊断，非HiVid同协议成绩。")

    def _url(self, vid, suffix=""):
        return f"/api/tvsum/experiments/{self.profile['id']}/cases/{vid}"+suffix

    def case(self, vid):return self._case(vid)

    def _case_impl(self, vid):
        row=self.rows[vid]
        methods={}
        for arm,scores in self.scores.items():
            metric=dict(self.metrics[arm][vid])
            # Read the original committed ranking; the supplement never creates a new prediction.
            old=self.old_metrics[arm][vid]
            metric["top5_indices"]=old["top5_indices"]
            value=dict(id=arm,available=True,status="baseline" if arm in ("B0","REZE_8B") else "complete",
                metric=metric,scores=scores[vid],top5=[dict(clip_id=i,start=2*i,end=min(2*i+2,row["duration"]),score=scores[vid][i]) for i in old["top5_indices"]],
                facts=[],values=[],groups=[],source_bindings=[],traces=[],record={},request={},raw_text="",background="",
                notice=self.description)
            if self.family=="memory":self._memory(vid,arm,value)
            elif self.family=="verifier":self._verifier(vid,arm,value)
            else:self._scoring(vid,arm,value)
            methods[arm]=value
        frames=[dict(f,url=self._url(vid,f"/frames/{f['id']}.png")) for f in row["frames"]]
        return dict(vid=vid,query=row["query"],duration=row["duration"],clip_count=row["clip_count"],scope="开发视频",
            experiment=self.profile,description=self.description,frames=frames,global_positions=row["global_positions"],original_top5=row["original_top5"],
            media=dict(available=Path(row["media_path"]).is_file(),url=self._url(vid,"/video.mp4")),methods=methods,
            provenance=dict(metric_supplement=str(self.supplement),metric_result_sha256=digest(self.supplement/"results.json")),
            independent_human_semantic_labels=0,new_experiment_calls=0)

    def _memory(self,vid,arm,value):
        if arm=="B0":return
        # F-local/FV-local are the new stage's F/FV_read outputs. Other arms retain their original traces.
        if arm not in ("F_local","FV_local"):
            value["notice"]+=" 此历史条件的完整输入见原始实验；本批次展示其冻结预测。"
            return
        stage=self.stages[vid];source_arm="F" if arm=="F_local" else "FV_read"
        data=self.stage(stage);key=f"{vid}__select_{source_arm}"
        attempt=data["ledger"][key]
        record=self.load(stage/"records"/f"{key}.json",attempt["record_sha256"])
        request=read(stage/"requests_sent"/f"{key}.json")
        canonical=json.dumps(request,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
        import hashlib
        if hashlib.sha256(canonical).hexdigest()!=record["request_sha256"]:raise ValueError("Selection request differs")
        memory=self.load(stage/("facts" if arm=="F_local" else "memory_read")/f"{vid}.json",request["generated_memory_sha256"])
        bank=memory["bank"];selected=set(memory["fact_ids"])
        value.update(record=record,request=request,raw_text=record["raw_text"],status=record["status"],
            groups=(record.get("parsed") or {}).get("groups",[]),source_bindings=record.get("source_bindings",[]),
            fact_ids=memory["fact_ids"],bank=bank,facts=[f for f in bank["facts"] if f["id"] in selected],
            fact_memory=memory["F"],value_memory=memory.get("V","") if arm=="FV_local" else "",
            read_audit=memory.get("read_audit",memory.get("packing_audit")),source_run=str(stage),record_sha256=attempt["record_sha256"],
            fallback=record["status"]!="complete" or not (record.get("parsed") or {}).get("groups"))
        if arm=="FV_local":
            kept={r["id"] for r in memory.get("packing_audit",{}).get("values",[]) if r.get("kept")}
            value["values"]=[v for v in bank.get("value_evidence",[]) if v["id"] in kept]

    def _verifier(self,vid,arm,value):
        if arm=="F_local":value["notice"]+=" 仅为原始F-local排序编码，没有新增核验响应。";return
        model_arm={"F_Cverify":"C_verify","F_V15old":"V_old","F_V15verify":"V_verify"}[arm]
        traces=self.replacements[arm][vid]["traces"]
        for pair in self.predictions["pairs"]:
            if pair["vid"]!=vid:continue
            output=self.predictions["outputs"][model_arm][pair["pair_id"]]
            action=next(t for t in traces if t["pair_id"]==pair["pair_id"])
            value["traces"].append(dict(id=pair["pair_id"],title=f"候选对 {pair['rank']+1} · {output['technical_status']}",
                pair=pair,output=output,action=action))
        value["raw_text"]="本组有五次独立成对核验，点击“逐次记录”查看；invalid也完整保留。"
        value["record"]={"comparison_traces":value["traces"],"source":str(self.root/VERIFIER)}
        value["fact_memory"]=value["traces"][0]["pair"]["F"] if value["traces"] else ""

    def _scoring(self,vid,arm,value):
        pred=self.raw_predictions[arm][vid]
        windows=pred.get("segments",[]);scores=pred.get("window_scores",[])
        value["background"]="" if arm=="REZE_8B" else self.backgrounds[vid]
        value["raw_text"]="每个窗口只生成一个Yes/No token，按其概率评分；该实验没有逐窗口文字理由或思考日志。"
        value["record"]={k:v for k,v in pred.items() if k not in ("scores_1s","scores_2s")}
        value["traces"]=[dict(id=f"w{i:06d}",title=f"窗口 {i+1} · {s[0]:g}–{s[1]:g}s · {scores[i]:.6f}",
            interval=s,score=scores[i],window_index=i) for i,s in enumerate(windows)]
        value["source_run"]=str(self.root/SCORING)
        value["notice"]+=" 原始窗口是3秒，最终评价使用2秒格；此处Top-5不是数据集GT。"

    def trace(self,vid,arm,trace_id):
        case=self.case(vid);value=case["methods"][arm]
        trace=next((t for t in value["traces"] if t["id"]==trace_id),None)
        if trace is None:raise KeyError(trace_id)
        if self.family=="verifier":
            # Cached controls can reside in older runs: the aggregate binds each output's record hash.
            output=trace["output"];key=output["request_id"];expected=output.get("record_sha256")
            stage=self.stages[vid];record_path=stage/"records"/f"{key}.json"
            if not record_path.exists():
                candidates=list(self.root.glob(f"revalue_tvsum_*/records/{key}.json"))
                candidates+=list(self.root.glob(f"revalue_tvsum_*/*/records/{key}.json"))
                record_path=next((p for p in candidates if expected and digest(p)==expected),None)
            if record_path is None or not expected:
                return dict(trace=trace,raw_record_available=False,notice="聚合保存的判断与来源已展示；未找到可核验的原始记录。")
            record=checked(record_path,expected)
            request_path=record_path.parent.parent/"requests_sent"/f"{key}.json"
            request=read(request_path) if request_path.exists() else None
            if request:
                import hashlib
                h=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()
                if h!=record["request_sha256"]:raise ValueError("Verifier request differs")
            positions=trace["pair"]["positions"]
            frames=[dict(case["frames"][i],role="本次核验输入") for i in positions]
            return dict(trace=trace,record=record,request=request,frames=frames,raw_record_available=True,
                        source_path=str(record_path),record_sha256=expected,original_receipt_bound=True)
        if self.family!="scoring50":raise KeyError(trace_id)
        index=trace["window_index"];cache=self.cache[vid][index]
        frames=[dict(id=f"w{index:06d}_{i}",pts=t[0],source_frame_id=cache["frame_indices"][i],
            url=self._url(vid,f"/frames/w{index:06d}_{i}.png")) for i,t in enumerate(cache["frame_timestamps"])]
        record=None;source_path=None
        if arm.endswith("27B"):
            condition=arm.split('_')[0]
            source_path=self.common_stage/"requests"/condition/vid/f"{index:06d}.result.json"
            record=read(source_path)
            if record["vid"]!=vid or record["window_index"]!=index or record["condition"]!=condition or record["readout"]["score"]!=trace["score"]:
                raise ValueError("Window record and frozen prediction differ")
        else:
            # The frozen final per-window prediction is available for every method; do not invent text output.
            record=dict(window_index=index,interval=trace["interval"],score=trace["score"],
                        source="冻结合并预测中的窗口读数；原始响应未在本接口展开。")
        condition=arm.split('_')[0]
        definition=self.stage(self.common_stage)["manifest"]["conditions"][condition]
        template_path=self.common_stage/"source_snapshot"/f"condition_{condition}"/"prompts.py"
        if digest(template_path)!=definition["prompt_sha256"]:raise ValueError("Frozen prompt source changed")
        request=dict(prompt_template_source=template_path.read_text(),template_sha256=definition["prompt_sha256"],
            frame_source=cache,background=value["background"],condition=condition,
            note="冻结提示模板源码与本次输入；不是解码还原的原生多模态wire。")
        return dict(trace=trace,record=record,request=request,frames=frames,background=value["background"],raw_record_available=True,
            source_path=str(source_path) if source_path else str(self.root/SCORING/"all_models_report_v2/merged_predictions.json"),
            record_sha256=digest(source_path) if source_path else None,original_receipt_bound=False,
            notice="窗口评分与冻结预测一致；原始响应展示当前文件SHA256。单token的length结束是该评分协议的正常行为。")

    def _image(self,vid,frame_id):
        row=self.rows[vid]
        if self.family=="scoring50":
            import re
            match=re.fullmatch(r"w(\d{6})_(\d+)",frame_id)
            if not match:raise KeyError(frame_id)
            index,position=map(int,match.groups())
            if not 0<=index<len(self.cache[vid]):raise KeyError(frame_id)
            entry=self.cache[vid][index]
            if not 0<=position<len(entry["frame_indices"]):raise KeyError(frame_id)
            if digest(entry["path"])!=entry["file_sha256"]:raise ValueError("Window input cache changed")
            pixels=np.load(entry["path"],mmap_mode="r",allow_pickle=False)[position]
        else:
            frame=next((f for f in row["frames"] if f["id"]==frame_id),None)
            if frame is None:raise KeyError(frame_id)
            pixels=np.load(row["frames_file"],mmap_mode="r",allow_pickle=False)[row["frames"].index(frame)]
            import hashlib
            if hashlib.sha256(pixels.tobytes()).hexdigest()!=frame["pixels_sha256"]:raise ValueError("TVSum pixels changed")
        output=io.BytesIO();Image.fromarray(pixels).save(output,format="PNG");return output.getvalue()

    def video_file(self,vid):
        row=self.rows[vid];path=Path(row["media_path"])
        with self._media_lock:
            stat=path.stat();signature=(stat.st_size,stat.st_mtime_ns)
            if self._media_verified.get(vid)!=signature:
                if digest(path)!=row["media_sha256"]:raise ValueError("TVSum media changed")
                self._media_verified[vid]=signature
        return path
