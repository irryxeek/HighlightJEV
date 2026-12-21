"""Freeze a source-disjoint sports montage pilot using only published inference outputs."""
import os
import csv
import gzip
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

DATA = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")))
REPO = Path(__file__).resolve().parents[1]
RUN = DATA/'svh_montage32_20261202_v1'
DOC = REPO/'docs/artifacts/highlightjev_svh_montage32_2026-12-02'
RELEASE = DATA/'svh_completion320_20261202_v2/evaluation/svhighlights_318_predictions.json.gz'
ROSTER = REPO/'docs/artifacts/highlightjev_svh_completion320_2026-12-01/official_320_roster.csv'
OLD = DATA/'svh_fused6_asr_20261201_v1/mean6'
RECOVERED = [DATA/'svh_completion320_20261201_v1/mt', DATA/'svh_completion47_20261202_v1/mt',
             DATA/'svh_completion320_20261202_v2/runs/soccer_1/mt']
SALT = 'HighlightJEV-SV32-playback-v1-20261202'

def read(path):
    return json.loads(path.read_bytes())

def save_once(path, obj):
    data = (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False)+'\n').encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f'Frozen file differs: {path}')
        return
    part = path.with_suffix('.building')
    part.write_bytes(data)
    part.replace(path)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def inputs(vid, historical):
    key = 'svh_'+vid
    if key in historical:
        entry = historical[key]
        capture = Path(entry['path'])
        assert sha(capture) == entry['sha256']
        grid = read(capture)
        f = OLD/'predictions'/f'{key}.json'
        assert sha(f) == read(OLD/'prediction_seal.json')['files'][key]
        rec = read(f)
        assert not rec['labels_read']
        return grid['row'], grid['bounds'], rec['arms']['asr']['events'], Path(entry['overview_case_dir'])/'media', f
    for store in RECOVERED:
        f = store/'predictions'/f'{key}.json'
        if f.is_file():
            grid = read(store/'grids'/f'{key}.json')
            rec = read(f)
            assert not rec['labels_read']
            npz = f.with_suffix('.npz')
            assert sha(npz) == rec['predictions_sha256'] == read(store/'prediction_seal.json')['files'][key]
            return grid['row'], grid['bounds'], rec['arm']['events'], store/'cases'/key/'media', f
    raise KeyError(vid)

def event_options(ev, grid, curve, duration):
    members = sorted(ev['writeback_cells'])
    assert members == list(range(members[0],members[-1]+1))
    start = max(ev['start'], grid[members[0]][0])
    end = min(duration, ev['end'], grid[members[-1]][1])
    # Ownership disambiguates shared five-cell margins; every 10s version fits one owner.
    earliest = 2 * math.ceil(start / 2)
    latest = 2 * math.floor((end-10) / 2)
    if earliest > latest:
        raise ValueError('No ten-second playable interval')
    peak = max(range(earliest//2, latest//2+5), key=lambda i: (curve[i],-i))
    core = 2*peak
    centered = max(earliest,min(latest,core-4))
    starts = sorted({max(earliest,min(latest,core-shift)) for shift in (0,2,4,6,8)})
    variants = [dict(id=f't{s}',start=s,end=s+10) for s in starts]
    return dict(id=ev['id'],seed=ev['seed'],start=ev['start'],end=ev['end'],owned_start=start,owned_end=end,
                core_start=core,core_end=core+2,score=curve[peak],m3_score=ev['score'],m3_enough=ev['enough'],
                m3_frame_pts=[f['pts'] for f in ev['frames']],baseline_variant_id=f't{centered}',variants=variants)

def main():
    assert sha(RELEASE)=='15f7a6567a45585fad35c901ecda1cec21abc451a678c27f19aa9db589c63154'
    with gzip.open(RELEASE) as f:
        curves={r['vid']:r['pred_saliency_scores'] for r in json.load(f)}
    historical = {e['key']:e for e in read(DATA/'svh_m2_anchor_event_full201_20261130_v1/scope.json')['cases']}
    with ROSTER.open() as fh:
        roster=[r for r in csv.DictReader(fh) if r['vid'] in curves]
    assert len(roster)==318
    chosen=[]; used=set(); game_rows=[]
    for sport in sorted({r['sport'] for r in roster}):
        pool=sorted((r for r in roster if r['sport']==sport),
                    key=lambda r: hashlib.sha256((SALT+'|'+r['youtube_id']+'|'+r['vid']).encode()).hexdigest())
        count=0
        for r in pool:
            if r['youtube_id'] in used:continue
            used.add(r['youtube_id'])
            chosen.append((r,'debug' if count==0 else 'eval'))
            count+=1
            if count==4:break
        assert count==4
    for roster_row,split in chosen:
        vid=roster_row['vid'];row,grid,events,media,f=inputs(vid,historical)
        assert row['source_video_id']==roster_row['youtube_id'] and len(events)==6 and len(grid)==256
        assert Path(row['video_path']).stat().st_size==row['media_size'] and (media/'video.pt').is_file() and (media/'overview.json').is_file()
        opts=sorted([event_options(e,grid,curves[vid],row['duration']) for e in events],key=lambda e:(-e['score'],e['core_start'],e['id']))
        for i,e in enumerate(opts,1):
            e['rank']=i
        g=dict(vid=vid, sport=roster_row['sport'],split=split,source_video_id=row['source_video_id'],
               video_path=row['video_path'], duration=row['duration'],media_size=row['media_size'],media_sha256=row['media_sha256'],
               media_dir=str(media),m3_archive=str(f),m3_archive_sha256=sha(f),events=opts)
        game_rows.append(g)
    game_rows.sort(key=lambda g:(g['split']!='debug',g['sport'],g['vid']))
    save_once(RUN/'manifest.json',dict(version=1,draw_salt=SALT,labels_read=False,submission_sha256=sha(RELEASE),games=game_rows))
    save_once(DOC/'selection.json',dict(manifest_sha256=sha(RUN/'manifest.json'),n_games=len(game_rows),n_sources=len(used),
              draw_salt=SALT,split={g['vid']:g['split'] for g in game_rows},variants=dict(Counter(len(e['variants']) for g in game_rows for e in g['events']))))
    print('Frozen',RUN/'manifest.json',read(DOC/'selection.json')['variants'])

if __name__=='__main__':
    main()
