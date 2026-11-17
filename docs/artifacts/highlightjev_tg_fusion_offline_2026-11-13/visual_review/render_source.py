"""Render already sampled frames with frozen scores; CPU only, no inference."""

import argparse
import json
import os
from pathlib import Path

import numpy as np

from highlightjev.contracts import file_digest, write_json
from highlightjev.tg_fusion_analysis import EXAMPLES


def main(source, analysis):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only review')
    import torch
    from PIL import Image, ImageDraw, ImageFont

    from highlightjev.official import add_vendor, tensor_digest

    torch.set_num_threads(2)
    spec = json.loads((source / 'scope.json').read_text())
    add_vendor(spec['vendor'])
    from videojev_hf.videojev_video import read_video

    destination = analysis / 'visual_review'
    destination.mkdir(exist_ok=False)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 17)
    figures, reviewed = [], []
    for key in EXAMPLES:
        row = next(r for r in spec['cases'] if r['key'] == key)
        audit = json.loads((analysis / 'cases' / key / 'audit.json').read_text())
        record = json.loads((source / 'inputs' / key / 'input.json').read_text())
        if file_digest(row['video_path']) != row['media_sha256']:
            raise ValueError('Original video changed')
        sample = read_video({'video_path': row['video_path'], 'duration': row['duration']}, spec['fps'],
            max_frames=spec['max_frames'])
        if tensor_digest(torch.from_numpy(sample['video'])) != record['raw_rgb_sha256']:
            raise ValueError('Review frames do not reproduce original RGB')
        if sample['decoded_times'].tolist() != record['decoded_pts']:
            raise ValueError('Review PTS differs from original')
        selected = audit['inspection_cells']
        sheet = Image.new('RGB', (1200, 65 + 290 * len(selected)), 'white')
        draw = ImageDraw.Draw(sheet)
        draw.text((12, 10), key + ' | ORIGINAL sampled frames, no new model input', fill='#19364a', font=font)
        for line, item in enumerate(selected):
            cell = audit['cells'][item['index']]
            a, b = cell['interval']
            y = 65 + line * 290
            label = (f'{a}-{b}s | GT={cell["gt_score"]:.3f}, positive={cell["positive_for_diagnostic"]} | '
                f'max={cell["scores"]["TG5_max"]:.3f} mean={cell["scores"]["TG5_mean"]:.3f} '
                f'single={cell["scores"]["TG_single"]:.3f}')
            draw.text((12, y), label, fill='#19364a', font=font)
            draw.text((12, y + 25), ', '.join(item['reasons']), fill='#627b88', font=font)
            for col, target in enumerate((a + .25, (a + b) / 2, b - .25)):
                index = int(np.argmin(abs(sample['times'] - target)))
                frame = Image.fromarray(sample['video'][index])
                frame.thumbnail((390, 205))
                x = col * 400 + 5
                sheet.paste(frame, (x, y + 55))
                draw.text((x, y + 263), f'old frame {index}, PTS={sample["decoded_times"][index]:.3f}s',
                    fill='#19364a', font=font)
                reviewed.append({'key': key, 'cell': item['index'], 'reasons': item['reasons'],
                    'old_frame_index': index, 'original_pts': float(sample['decoded_times'][index]),
                    'raw_rgb_sha256': record['raw_rgb_sha256'], 'new_inference_input': False})
        image_path = destination / (key + '_frames.png')
        sheet.save(image_path)
        figures.append(image_path)
        del sample, sheet
    if torch.cuda.is_initialized():
        raise RuntimeError('CPU visual review initialized CUDA')
    write_json(destination / 'receipt.json', {'fixed_examples': list(EXAMPLES), 'frames': reviewed,
        'all_original_RGB_and_PTS_verified': True, 'new_model_calls': 0, 'gpu_seconds': 0,
        'files': {p.name: file_digest(p) for p in figures}})
    print(json.dumps({'cases': len(EXAMPLES), 'displayed_original_frames': len(reviewed),
        'destination': str(destination), 'new_model_calls': 0}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--analysis', type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.analysis)
