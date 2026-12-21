"""Prepare target-only WhisperX words for the frozen six SVHighlights fixed-five events."""
import os
from collections import Counter
import json
from math import isfinite
from pathlib import Path

from highlightjev.contracts import file_digest
from highlightjev.valen_timechoice_driver import once


PREVIOUS = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/svh_m2_anchor_event_full201_20261130_v1")
RUN = PREVIOUS.parent / 'svh_fused6_asr_20261201_v1/asr'
DOCS = Path(__file__).resolve().parents[1] / 'docs/artifacts'
INDEX = DOCS / 'highlightjev_svh_audio_cap_2026-12-01/audio_sources/whisper_index.json'
FIXED = 'fixed5_peak6'


def target_transcript(words, start, end):
    groups = {}
    kept = []
    for i, word in enumerate(words):
        a, b, text = word.get('start'), word.get('end'), word.get('word')
        if not (isinstance(a, (int, float)) and isinstance(b, (int, float)) and
                isfinite(a) and isfinite(b) and 0 <= a < b and
                isinstance(text, str) and text.strip() and b > start and a < end):
            continue
        kept.append((max(a, start), min(b, end), i, ' '.join(text.split())))
    kept.sort()
    for a, b, i, text in kept:
        bin_index = int((a - start) // 4)
        groups.setdefault(bin_index, []).append((a, b, text))
    lines = [f'[{items[0][0]:.2f}–{max(b for _, b, _ in items):.2f}s] '
             + ' '.join(t for _, _, t in items) for items in groups.values()]
    intro = 'Time-stamped broadcast transcript within the target event (absolute video seconds):'
    return {'start': start, 'end': end, 'word_count': len(kept),
            'source_word_indices': [i for _, _, i, _ in kept],
            'prompt_text': '\n'.join([intro, *lines]) if lines else ''}


def main():
    index = json.loads(INDEX.read_bytes())
    tar_path = Path(index['path'])
    assert file_digest(tar_path) == index['sha256']
    scope = json.loads((PREVIOUS / 'scope.json').read_bytes())
    predictions = json.loads((PREVIOUS / 'prediction_seal.json').read_bytes())
    assert predictions['scope_sha256'] == file_digest(PREVIOUS / 'scope.json')
    hashes, tally = {}, Counter()
    with tar_path.open('rb') as tar:
        for item in scope['cases']:
            key = item['key']
            case_file = Path(item['path'])
            assert file_digest(case_file) == item['sha256']
            row = json.loads(case_file.read_bytes())['row']
            assert row['source_video_id'] == item['source_video_id']
            pred_file = PREVIOUS / 'predictions' / (key + '.json')
            assert file_digest(pred_file) == predictions['files'][key]
            events = json.loads(pred_file.read_bytes())['arms'][FIXED]['events']
            record = index['matches'][row['vid']]
            tar.seek(record['data_offset'])
            words = json.loads(tar.read(record['bytes']))
            assert len(words) == record['words'] and len(events) == 6
            contents = {e['id']: target_transcript(words, e['start'], e['end']) for e in events}
            assert len(contents) == len(events)
            path = RUN / 'transcripts' / (key + '.json')
            once(path, {'key': key, 'vid': row['vid'], 'source_video_id': row['source_video_id'],
                        'sha256_whisper': index['sha256'], 'source_member': record['member'],
                        'sha256_fixed5': predictions['files'][key], 'events': contents})
            hashes[key] = file_digest(path)
            tally['events'] += len(events)
            tally['with_words'] += sum(bool(t['word_count']) for t in contents.values())
            tally['words'] += sum(t['word_count'] for t in contents.values())
    assert len(hashes) == 201 and tally['events'] == 1206 and tally['with_words'] == 1204
    once(RUN / 'transcript_seal.json', {'files': hashes, 'counts': dict(tally),
         'index_sha256': file_digest(INDEX), 'archive_sha256': index['sha256'],
         'prediction_seal_sha256': file_digest(PREVIOUS / 'prediction_seal.json'),
         'labels_read': False, 'script_sha256': file_digest(Path(__file__)),
         'selection': 'All positive-duration timestamped words intersecting the half-open target interval. Clip timestamps to target; sort by start then end/source index; group by 4s onset bin relative to target start. Empty transcript has empty prompt.'})
    print(f'{len(hashes)} sources {dict(tally)}', flush=True)


if __name__ == '__main__':
    main()
