"""CPU review sheets from the exact old RGB frames, without new model inputs."""

import argparse
import os
import textwrap
from pathlib import Path

import numpy as np

from highlightjev.campaign import read
from highlightjev.contracts import file_digest, write_json


def main(source, analysis):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only visual review required')
    import torch
    from PIL import Image, ImageDraw, ImageFont

    from highlightjev.official import add_vendor, tensor_digest

    torch.set_num_threads(2)
    spec, result = read(source / 'scope.json'), read(analysis / 'results.json')
    add_vendor(spec['vendor'])
    from videojev_hf.videojev_video import read_video

    output = analysis / 'visual_review'
    output.mkdir(exist_ok=False)
    font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 17)
    frames, files = [], {}
    for key, example in result['examples'].items():
        row = next(r for r in spec['cases'] if r['key'] == key)
        record = read(source / 'inputs' / key / 'input.json')
        if file_digest(row['video_path']) != row['media_sha256']:
            raise ValueError('Source video changed')
        sample = read_video({'video_path': row['video_path'], 'duration': row['duration']}, spec['fps'], max_frames=spec['max_frames'])
        if (tensor_digest(torch.from_numpy(sample['video'])) != record['raw_rgb_sha256']
                or sample['decoded_times'].tolist() != record['decoded_pts']):
            raise ValueError('Old sampled RGB/PTS not reproduced')
        profiles = example['profiles']
        header = [key + ' | original sampled frames | ' + example['selection'],
            *textwrap.wrap(row['query'], 125)]
        top = 30 + 25 * len(header)
        sheet = Image.new('RGB', (1200, top + 310 * len(profiles)), 'white')
        draw = ImageDraw.Draw(sheet)
        for j, text in enumerate(header):
            draw.text((10, 10 + j * 25), text, font=font, fill='#19364a')
        for j, profile in enumerate(profiles):
            a, b = profile['interval']
            y = top + 310 * j
            scores = profile['scores']
            ranks = profile['ranks']
            desc = (f'{a}-{b}s | GT={profile["gt_saliency"]} | max={scores["TG5_M2M4_max"]:.3f} '
                f'rank{ranks["TG5_M2M4_max"]} | mean={scores["TG5_M2M4_mean"]:.3f} '
                f'rank{ranks["TG5_M2M4_mean"]} | single={scores["TG_single"]:.3f}')
            draw.text((10, y), desc, font=font, fill='#19364a')
            draw.text((10, y + 25), ' / '.join(f'{d}={v:.3f}' for d, v in profile['dimensions'].items()),
                font=font, fill='#536b7c')
            for col, target in enumerate((a + .25, (a + b) / 2, b - .25)):
                index = int(np.argmin(abs(sample['times'] - target)))
                image = Image.fromarray(sample['video'][index])
                image.thumbnail((390, 225))
                x = 5 + col * 400
                sheet.paste(image, (x, y + 55))
                draw.text((x, y + 283), f'old frame {index}, PTS={sample["decoded_times"][index]:.3f}s',
                    font=font, fill='#19364a')
                frames.append({'key': key, 'clip': [a, b], 'old_frame_index': index,
                    'PTS': float(sample['decoded_times'][index]), 'original_RGB_sha256': record['raw_rgb_sha256']})
        p = output / (key + '.png')
        sheet.save(p)
        files[p.name] = file_digest(p)
    if torch.cuda.is_initialized():
        raise RuntimeError('CPU review initialized CUDA')
    write_json(output / 'receipt.json', {'cases': list(result['examples']), 'frames': frames,
        'RGB_and_PTS_verified': True, 'new_experiment_model_calls': 0, 'gpu_seconds': 0,
        'new_sampling_for_inference': False, 'files': files,
        'review_limit': 'Sparse original frames; assistant visual review is not independent human annotation'})
    print({'cases': len(files), 'original_frames_displayed': len(frames), 'output': str(output)})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--analysis', required=True, type=Path)
    args = parser.parse_args()
    main(args.source, args.analysis)
