"""CPU-only 27B processor/grammar bridge on a frozen original-seven input."""
import importlib.metadata
import torch
import xgrammar
from transformers import AutoProcessor
from util import *
from core import *
from fact.fact_contract import fact_schema
from fact.prompts import memory_prompt
from fact.contract import choice_schema
from verifier.contract import output_schema,mock_response,inspect
from verifier.prompts import prompt

gt_guard();torch.set_num_threads(2)
row=read(ROOT/'inputs/soccer_39/row.json')
processor=AutoProcessor.from_pretrained(MODEL,local_files_only=True)
compiler=xgrammar.GrammarCompiler(xgrammar.TokenizerInfo.from_huggingface(processor.tokenizer),max_threads=2)
count=lambda text:len(processor.tokenizer.encode(text,add_special_tokens=False))
meta={row['frames'][p]['id']:{'pts':row['frames'][p]['pts']} for p in row['groups'][0]}
requests=[prepare_request(processor,row,row['groups'][0],memory_prompt(row,0),fact_schema(meta),1024,'memory','CPU_MEMORY'),
    prepare_request(processor,row,row['selection_positions'],select_body(row,'D'),choice_schema(row['choice_map'],()),1536,'D','CPU_D')]
pair=build_pairs(row,order(row['scores']),None,[],count)[0]
for arm in ('C_verify','V_verify'):
    requests.append(prepare_request(processor,row,pair['positions'],prompt(pair,arm),output_schema(pair,arm),1536,arm,'CPU_'+arm))
for request in requests:compiler.compile_json_schema(request['schema'])
if inspect(json.dumps(mock_response(pair)),pair,'V_verify')['status']!='complete':raise ValueError('Uncertainty fixture failed')
old=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_sparse7_8b_v1_1_2026-11-09/inputs/soccer_39/D_request.json')
previous=read(old)
if previous['body']!=requests[1]['body'] or previous['pixel_sha256']!=requests[1]['pixel_sha256']:
    raise ValueError('Prompts or image pixels changed in model-only bridge')
profile=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_tvsum_dense_memory_10v_27b_v1_2026-11-06/manifest.json')
old_engine=read(profile)['engine']
allowed={'limit_mm_per_prompt','structured_outputs_config'}
differences={k:dict(previous=old_engine.get(k),new=ENGINE.get(k))
    for k in set(old_engine)|set(ENGINE) if old_engine.get(k)!=ENGINE.get(k)}
if set(differences)-allowed:raise ValueError('Unexpected change to known TP4 engine profile')
audit=Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_tvsum_dense_memory_10v_27b_v1_2026-11-06/model_verification.json')
verified=read(audit)
if verified['revision']!=REVISION:raise ValueError('Wrong model revision')
for name,expected in verified['stats'].items():
    st=(Path(MODEL)/name).stat()
    if [st.st_size,st.st_mtime_ns]!=expected:raise ValueError('Changed 27B files')
write(ROOT.parent/'cpu_27b_bridge.json',dict(at=now(),passed=True,model=MODEL,revision=REVISION,
    checks=[{k:r[k] for k in ('stage','prompt_tokens_cpu','output_cap','prompt_ids_sha256','processor_pixels_sha256')} for r in requests],
    same_D_body_and_image_pixels_as_8b=True,old_D_sha256=sha(old),
    known_working_tp4_profile_reviewed=True,profile_path=str(profile),profile_sha256=sha(profile),
    engine_profile_differences=differences,engine=ENGINE,actual_context_cap=CONTEXT,
    model_verification_receipt=str(audit),model_verification_sha256=sha(audit),all_weights_rehashed_this_round=False,
    versions={p:importlib.metadata.version(p) for p in ('transformers','torch','vllm','xgrammar')},
    model_calls=0,gpu_seconds=0,labels_read=False),new=True)
print('27B CPU input/grammar bridge passed',flush=True)
