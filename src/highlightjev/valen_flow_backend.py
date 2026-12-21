"""Evidence-bound native Valen forward for the staged highlight flow."""
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import time
from pathlib import Path

import numpy as np
from PIL import Image

from .campaign import atomic, read
from .contracts import digest, file_digest
from .official import add_vendor, tensor_digest
from .valen_score import CONTEXT, MODEL_REVISION, VISUAL_TOKENS, PreparedProcessor, load_processor, native_module

MODEL = Path(os.environ.get("HIGHLIGHTJEV_VALEN_PATH", os.path.expanduser("~/.local/share/highlightjev/models/Valen-Decision-1.5-4B")))
OLD = Path(os.environ.get("JEV_MODEL_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/runs/valen_choice_review_qv20_mr20_20261118_v1")
VENDOR = Path(os.environ.get("JEV_MODEL_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/vendor/VideoJev")
OVERVIEW_TOKENS = 6144
LOCAL_TOKENS = 2048
MAX_IMAGES = 24
CONTEXT_VERSION = 'flow_rgb_6144_2048_v1'


def append_json(path, record):
    with Path(path).open('a', encoding='utf-8') as f:
        f.write(json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n')
        f.flush()
        os.fsync(f.fileno())


def save_rgb(directory, array, pts, role):
    rgb_sha = hashlib.sha256(array.tobytes()).hexdigest()
    name = f'{round(pts * 1e6):012d}-{rgb_sha[:12]}.png'
    path = directory / name
    if not path.exists():
        image = Image.fromarray(array)
        image.thumbnail((896, 896), Image.Resampling.LANCZOS)
        tmp = path.with_suffix('.tmp')
        image.save(tmp, format='PNG', compress_level=1)
        tmp.replace(path)
    return {'path': str(path.resolve()), 'pts': float(pts), 'sha256': file_digest(path),
            'source_rgb_sha256': rgb_sha, 'role': role}


def prepare_overview(row, directory, processor):
    import torch
    from transformers.video_utils import VideoMetadata

    add_vendor(VENDOR)
    from timejev.vision import resolution_for_budget
    from videojev_hf.videojev_video import read_video

    ref = None
    if row.get('frozen_overview_file'):
        ref_path = Path(row['frozen_overview_file'])
        if file_digest(ref_path) != row['reference_input_sha256']:
            raise ValueError('Whole-video sampling reference changed')
        ref = read(ref_path)
        if ref['video_sha256'] != row['media_sha256'] or ref['requested_fps'] != 2:
            raise ValueError('Whole-video sampling reference belongs to a different input')
    ready = directory / 'overview.json'
    if ready.exists():
        meta = read(ready)
        if (meta['source_sha256'] != row['media_sha256'] or meta['version'] != CONTEXT_VERSION
                or file_digest(directory / 'video.pt') != meta['tensor_file_sha256']):
            raise ValueError('Frozen overview input changed')
        if ref and (meta['whole_rgb_sha256'] != ref['raw_rgb_sha256']
                    or [f['pts'] for f in meta['frames']] != ref['decoded_pts']
                    or meta['sampling_times'] != ref['requested_times'] or meta['fps'] != ref['fps']):
            raise ValueError('Cached source frames differ from the frozen overview')
        return meta
    if file_digest(row['video_path']) != row['media_sha256']:
        raise ValueError('Source video hash mismatch')
    sample_row = row | {'duration': ref['target_duration']} if ref else row
    sample = read_video(sample_row, 2., max_frames=512)
    video = sample['video']
    if ref and (sample['times'].tolist() != ref['requested_times'] or sample['fps'] != ref['fps']):
        raise ValueError('Sampling grid differs from the bound whole-video reference')
    if ref is None:
        ref = read(OLD / 'inputs' / row['key'] / 'input.json')
    raw_digest = tensor_digest(torch.from_numpy(video))
    actual_pts = sample['decoded_times'].tolist()
    if raw_digest != ref['raw_rgb_sha256'] or actual_pts != ref['decoded_pts']:
        raise ValueError('Original whole-video RGB or PTS do not match frozen sample')
    n, height, width = video.shape[:3]
    resolution = resolution_for_budget(processor, n, height, width, OVERVIEW_TOKENS)
    metadata = VideoMetadata(total_num_frames=n, fps=sample['fps'], frames_indices=list(range(n)))
    encoded = processor.video_processor(
        videos=[video], video_metadata=[metadata], do_sample_frames=False, return_metadata=True,
        size={'shortest_edge': processor.video_processor.size['shortest_edge'],
              'longest_edge': n * resolution['max_frame_pixels']}, return_tensors='pt')
    tensors = {k: encoded[k] for k in ('pixel_values_videos', 'video_grid_thw')}
    count = int(tensors['video_grid_thw'].prod(-1).sum()) // 4
    if count != resolution['visual_tokens'] or count > OVERVIEW_TOKENS:
        raise ValueError('Unexpected whole-video token count')
    tmp = directory / 'video.pt.tmp'
    torch.save(tensors, tmp)
    tmp.replace(directory / 'video.pt')
    frames = [save_rgb(directory / 'frames', frame, pts, 'overview') for frame, pts in zip(video, actual_pts, strict=True)]
    meta = {'version': CONTEXT_VERSION, 'source_sha256': row['media_sha256'],
            'whole_rgb_sha256': raw_digest, 'frames': frames, 'fps': float(sample['fps']),
            'sampling_times': sample['times'].tolist(), 'resolution': resolution, 'visual_tokens': count,
            'tensor_file_sha256': file_digest(directory / 'video.pt'),
            'pixel_sha256': tensor_digest(tensors['pixel_values_videos'])}
    atomic(ready, meta)
    return meta


def decoded_frames(path, spans, max_frames, directory, role, require_new=()):
    """Seek locally, use only source PTS within each span; prefer previously unseen timestamps."""
    import av

    old_times = {round(x, 6) for x in require_new}
    retained = []
    with av.open(path) as container:
        stream = container.streams.video[0]
        stream.thread_count = 1
        first_frame = next(container.decode(stream))
        origin = float(first_frame.pts * first_frame.time_base)
        per_span = max(1, max_frames // len(spans))
        for start, end in spans:
            count = max(1, min(per_span, math.ceil((end - start) * 8)))
            # Midpoints avoid concentrating evidence on the previously seen 2 Hz timestamps.
            targets = start + (np.arange(count) + 0.5) * (end - start) / count
            container.seek(int((origin + start) / stream.time_base), stream=stream, backward=True)
            best = [None] * count
            for f in container.decode(stream):
                if f.pts is None:
                    continue
                pts = float(f.pts * f.time_base) - origin
                if pts < start:
                    continue
                if pts >= end:
                    break
                index = min(count - 1, int((pts - start) * count / (end - start)))
                quality = (round(pts, 6) in old_times, abs(pts - targets[index]), pts)
                if best[index] is None or quality < best[index][0]:
                    best[index] = quality, pts, f
            for entry in best:
                if entry is not None:
                    _, pts, frame = entry
                    retained.append(save_rgb(directory, frame.to_ndarray(format='rgb24'), pts, role))
    return retained


class Backend:
    """One local checkpoint per worker. Cached requests bind image content, questions and their order."""

    def __init__(self, model_path=MODEL, root=None, *, load_model=True, deadline=None):
        import torch

        self.model_path, self.root = Path(model_path).resolve(), Path(root).resolve()
        self.deadline = deadline
        self.processor = load_processor(self.model_path)
        self.model = None
        self.compiler_class = native_module(self.model_path, 'compiler').Compiler
        self.answer_fn = native_module(self.model_path, 'responses').answer
        self.row = None
        self.attempts = self.tokens = self.readouts = 0
        self.source_hash = file_digest(__file__)
        if load_model:
            if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
                raise RuntimeError('Expected exactly one user-assigned CUDA GPU')
            cls = native_module(self.model_path, 'modeling_valen').ValenQwenForDecisionMaking
            cfg = native_module(self.model_path, 'configuration_valen').ValenQwenConfig
            model, info = cls.from_pretrained(self.model_path,
                config=cfg.from_pretrained(self.model_path, local_files_only=True), local_files_only=True,
                dtype='auto', attn_implementation='sdpa', output_loading_info=True)
            if any(info.values()) or any(p.dtype != torch.float32 for p in model.head.parameters()):
                raise ValueError('Valen strict checkpoint/head validation failed')
            self.model = model.to('cuda:0').eval().requires_grad_(False)

    def open_case(self, row):
        import torch
        from transformers.video_utils import VideoMetadata

        self.row = row
        self.folder = self.root / 'cases' / row['key']
        self.folder.mkdir(exist_ok=True, parents=True)
        for name in ('media', 'media/frames', 'responses'):
            (self.folder / name).mkdir(exist_ok=True)
        media = self.folder / 'media'
        with (media / 'prepare.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.overview = prepare_overview(row, media, self.processor)
        self.vensors = torch.load(media / 'video.pt', map_location='cpu', weights_only=True)
        n = len(self.overview['frames'])
        self.vensors['video_metadata'] = [VideoMetadata(total_num_frames=n, fps=self.overview['fps'],
                                                        frames_indices=list(range(n)))]
        self.vreplacement = self.processor.replace_video_token(self.vensors, 0)
        self.case_processor = copy.copy(self.processor)
        self.case_processor._process_videos = self._cached_video
        self._last_id = self._last_compiler = self._last_state = None
        self.admitted = set()
        if (self.folder / 'evidence.jsonl').exists():
            self.admitted = {json.loads(x)['id'] for x in (self.folder/'evidence.jsonl').read_text().splitlines()}
        return self

    def _cached_video(self, videos, **kwargs):
        if videos != [self.row['video_path']]:
            raise ValueError('Requested overview differs from preprocessed video')
        return dict(self.vensors), [self.vreplacement]

    def evidence(self, spans, *, mode='local', text=''):
        spans = [(float(s), float(e)) for s, e in spans]
        if (not spans or len(spans) > MAX_IMAGES or any(not 0 <= s < e <= self.row['duration'] + 1e-6
                for s,e in spans) or not isinstance(text, str)):
            raise ValueError('Invalid evidence span/text')
        if '<|' in text:
            raise ValueError('Input evidence contains a reserved delimiter')
        frames = []
        source = self.overview['frames']
        directory = self.folder / 'media' / 'frames'
        if mode == 'local':
            for s,e in spans:
                eligible = [f for f in source if s <= f['pts'] < e]
                if not eligible:
                    eligible = decoded_frames(self.row['video_path'], [(s,e)], 1, directory, 'fallback')
                if not eligible:
                    continue
                frames.extend(min(eligible, key=lambda f: (abs(f['pts']-t), f['pts']))
                              for t in (s, (s+e)/2, e))
        elif mode in ('dense', 'context', 'ocr'):
            n = 4 if mode == 'ocr' else MAX_IMAGES
            frames = decoded_frames(self.row['video_path'], spans, n, directory, mode,
                                    [f['pts'] for f in source])
        else:
            raise ValueError(f'Unknown evidence mode: {mode}')
        frames = list({(f['pts'],f['sha256']): f for f in frames}.values())
        if not frames or len(frames) > MAX_IMAGES:
            raise ValueError('No real image or too many images in requested evidence')
        record = {'spans': spans, 'mode': mode, 'text': text, 'frames': frames,
                  'source_sha256': self.row['media_sha256'], 'overview_sha256': self.overview['pixel_sha256'],
                  'overview_pts_count': len(source), 'audio_input': False}
        record['id'] = digest(record)
        if record['id'] not in self.admitted:
            append_json(self.folder/'evidence.jsonl', record)
            self.admitted.add(record['id'])
        return record

    def _compiler(self, evidence):
        if evidence['id'] == self._last_id:
            return self._last_compiler, self._last_state
        if evidence['source_sha256'] != self.row['media_sha256'] or evidence['id'] != digest(
                {k:v for k,v in evidence.items() if k != 'id'}):
            raise ValueError('Evidence binding mismatch')
        path = str(Path(self.row['video_path']).resolve())
        hashes = {path: self.row['media_sha256']}
        content = [{'type': 'video_url', 'video_url': {'url': path}},
                   {'type': 'text', 'text': f"Sampled overview of this {self.row['duration']:.3f} second video. "
                    "The following source images show actual timestamps on its timeline. "
                    "Only use available visual and explicitly transcribed evidence. No raw audio is supplied."}]
        images = []
        for f in evidence['frames']:
            frame_path = str(Path(f['path']).resolve())
            if file_digest(frame_path) != f['sha256']:
                raise ValueError('Local source image changed')
            hashes[frame_path] = f['sha256']
            with Image.open(frame_path) as im:
                images.append(im.convert('RGB'))
            content.extend([{'type':'text','text':f"Source frame at {f['pts']:.6f} seconds."},
                            {'type':'image_url','image_url':{'url':frame_path}}])
        if evidence['text']:
            content.append({'type':'text','text':evidence['text']})
        messages = [{'role':'user','content':content}]
        native = [{'role':'user','content':[{'type':i['type'].removesuffix('_url'), 'path':i[i['type']]['url']}
                  if i['type'].endswith('_url') else i for i in content]}]
        rendered = self.processor.apply_chat_template(native, tokenize=False, add_generation_prompt=False)
        # Per-image caps sum to at most the reserved spatial budget for all possible frame counts.
        cap = min(512, LOCAL_TOKENS // len(images))
        encoded = self.case_processor(images=images, videos=[self.row['video_path']], text=[rendered],
            images_kwargs={'size': {'shortest_edge': 4*1024, 'longest_edge': cap*1024}}, return_tensors='pt')
        base = {k:v for k,v in encoded.items() if k in ('input_ids','attention_mask','mm_token_type_ids',
                'pixel_values','image_grid_thw','pixel_values_videos','video_grid_thw')}
        actual_tokens = int(base['image_grid_thw'].prod(-1).sum()) // 4 + self.overview['visual_tokens']
        if (actual_tokens > VISUAL_TOKENS or len(base['image_grid_thw']) != len(images)
                or self.overview['visual_tokens'] != int((base['input_ids'] == self.processor.video_token_id).sum())
                or actual_tokens - self.overview['visual_tokens'] != int((base['input_ids'] == self.processor.image_token_id).sum())):
            raise ValueError(f'Native multimodal grid mismatch ({actual_tokens} visual tokens)')
        compiler = self.compiler_class(PreparedProcessor(self.processor.tokenizer, base, native),
            max_length=CONTEXT, execution='shared_state', verified_media_hashes=hashes)
        self._last_id, self._last_compiler, self._last_state = evidence['id'], compiler, {'messages':messages}
        return compiler, self._last_state

    def compile(self, evidence, questions):
        compiler, shared = self._compiler(evidence)
        state = compiler.compile({'request':{'state':shared,'questions':questions}})
        if not state.inputs or [q.qid for q in state.questions] != list(questions):
            raise ValueError('Decision-head readout count/order differs')
        return state

    def ask(self, label, evidence, questions):
        import torch

        if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,180}', label):
            raise ValueError('Invalid request label')
        identity = digest({'revision': MODEL_REVISION, 'backend':self.source_hash,'evidence':evidence['id'],
                           'questions':list(questions.items()),'ordered_options':[
                           list(q.get('criteria',{}).items()) if isinstance(q.get('criteria'),dict)
                           else q.get('criteria') for q in questions.values()]})
        folder = self.folder/'responses'
        slot = folder/(label+'.json')
        with (folder/(label+'.lock')).open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if slot.exists():
                rec = read(slot)
                if rec['identity'] != identity or rec['status'] != 'complete':
                    raise RuntimeError(f'Frozen {label}: changed identity or already attempted')
                return rec['answers']
            state = self.compile(evidence,questions)
            if self.model is None:
                raise RuntimeError('CPU-only backend cannot issue inference requests')
            if self.deadline is not None and time.monotonic() >= self.deadline:
                raise TimeoutError('Worker lifecycle budget reached')
            if state.logical_tokens > CONTEXT:
                raise ValueError('Context ceiling exceeded')
            self.attempts += 1
            self.tokens += state.logical_tokens
            self.readouts += len(questions)
            event = {'label':label,'identity':identity,'evidence':evidence['id'],'input_tokens':state.logical_tokens,
                     'readouts':len(questions),'source':self.row['media_sha256'],'started':time.time(),
                     'ids_sha256':tensor_digest(state.inputs['input_ids']),'worker':os.getpid()}
            request = {'identity':identity,'label':label,'questions':questions,'evidence':evidence['id']}
            atomic(slot, request | {'status':'started'})
            append_json(self.folder/'requests.jsonl',event|{'status':'started'})
            begin = time.monotonic()
            try:
                with torch.inference_mode():
                    logits = self.model.forward_state(state)
                torch.cuda.synchronize()
                answers = {q.qid:self.answer_fn(q, z, 1.) for q,z in zip(state.questions,logits,strict=True)}
                if answers.keys() != questions.keys():
                    raise ValueError('Native response missing a question')
            except Exception as exc:
                atomic(slot,request|{'status':'failed','error':repr(exc)})
                append_json(self.folder/'requests.jsonl',event|{'status':'failed','error':repr(exc),
                            'seconds':time.monotonic()-begin})
                raise
            atomic(slot,request|{'status':'complete','answers':answers})
            append_json(self.folder/'requests.jsonl',event|{'status':'complete','seconds':time.monotonic()-begin})
            atomic(self.folder/'backend_progress.json',{'latest':label,'worker':os.getpid(),
                   'worker_attempts':self.attempts,'worker_tokens':self.tokens,'heartbeat':time.time()})
            return answers
