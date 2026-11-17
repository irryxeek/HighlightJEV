"""Label-blind clip/PTS bindings under the original 0.5-second locality rule."""

import math


TOLERANCE = 0.5


def make_choice_map(row):
    frames=row['frames']
    count=row['clip_count']
    if type(count) is not int or count<1:
        raise ValueError('Invalid complete 2-second grid')
    if len({f['id'] for f in frames})!=len(frames):
        raise ValueError('Duplicate source frame ID')
    if any(not isinstance(f['pts'],(int,float)) or isinstance(f['pts'],bool) or
           not math.isfinite(f['pts']) or f['pts']<0 for f in frames):
        raise ValueError('Invalid true source PTS')
    result={}
    for clip in range(count):
        eligible=[f for f in frames if 2*clip-TOLERANCE<=f['pts']<=2*(clip+1)+TOLERANCE]
        if eligible:
            anchor=min(eligible,key=lambda f:(abs(f['pts']-(2*clip+1)),f['pts'],f['id']))
            choice=f'c{clip:04d}_{anchor["id"]}'
            result[choice]=dict(clip_id=clip,frame_id=anchor['id'],pts=anchor['pts'])
    # Same set of clips that could pass the previous checker with any available
    # frame citation; only its representation is now pre-bound.
    old_domain={clip for clip in range(count) if any(
        2*clip-TOLERANCE<=f['pts']<=2*(clip+1)+TOLERANCE for f in frames)}
    if {v['clip_id'] for v in result.values()}!=old_domain:
        raise ValueError('Pre-binding changed the admissible old time domain')
    return result


def render_choice_table(choice_map):
    return '\n'.join(f'{key} = clip {v["clip_id"]} [{2*v["clip_id"]},{2*(v["clip_id"]+1)}) '
                     f'anchor {v["frame_id"]}@{v["pts"]:.6f}s' for key,v in choice_map.items())
