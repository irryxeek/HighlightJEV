"""CPU-only supplementary percentage-GT AP on frozen TVSum 2-second curves."""
import numpy as np
from sklearn.metrics import average_precision_score


def targets(gt, percent, include_boundary_ties=False):
    gt = np.asarray(gt, dtype=np.float64)
    if gt.ndim != 1 or not np.isfinite(gt).all() or percent not in (15, 50):
        raise ValueError('Expected finite one-dimensional GT and percent 15 or 50')
    k = len(gt) * percent // 100
    if not 0 < k < len(gt):
        raise ValueError('Too few clips for nonempty percentage targets')
    order = np.lexsort((np.arange(len(gt)), -gt))
    y = np.zeros(len(gt), dtype=np.int8)
    y[order[:k]] = 1
    tied = bool(gt[order[k - 1]] == gt[order[k]])
    cutoff = float(gt[order[k - 1]])
    if include_boundary_ties:
        y = (gt >= cutoff).astype(np.int8)
    return y, dict(k=k, positives=int(y.sum()), n=len(gt),
                  cutoff=cutoff, boundary_tie=tied)


def independent_ap(y, scores):
    """Threshold-group AP: no arbitrary ordering within prediction ties."""
    y, scores = np.asarray(y), np.asarray(scores)
    order = np.argsort(-scores, kind='stable')
    ys, ss = y[order], scores[order]
    ends = np.r_[np.flatnonzero(ss[:-1] != ss[1:]), len(ss)-1]
    hits = np.cumsum(ys)[ends]
    increments = np.diff(np.r_[0, hits]) / y.sum()
    return float(np.sum(increments * hits / (ends + 1)))


def checked_ap(y, scores):
    result = float(average_precision_score(y, scores))
    if abs(result-independent_ap(y, scores)) > 1e-12:
        raise AssertionError('Independent AP disagrees with sklearn')
    return 100 * result


def video_metrics(scores, annotations):
    scores = np.asarray(scores, dtype=np.float32)
    anno = np.asarray(annotations, dtype=np.float64)
    if (scores.ndim != 1 or anno.shape != (len(scores), 20)
            or not np.isfinite(scores).all() or not np.isfinite(anno).all()
            or np.any((scores < 0) | (scores > 1))
            or np.any((anno < 1) | (anno > 5))):
        raise ValueError('Invalid curve/annotation values or mismatched N x 20 shape')
    out = dict(n_clips=len(scores), unique_prediction_scores=len(np.unique(scores)),
               primary={}, per_annotator={}, inclusive_boundary={}, targets={})
    for pct in (15, 50):
        metric = f'mAP{pct}'
        y, info = targets(anno.mean(axis=1), pct)
        inclusive, inc = targets(anno.mean(axis=1), pct, True)
        out['primary'][metric] = checked_ap(y, scores)
        out['inclusive_boundary'][metric] = checked_ap(inclusive, scores)
        personal = [targets(anno[:, j], pct)[0] for j in range(20)]
        out['per_annotator'][metric] = float(np.mean([checked_ap(t, scores) for t in personal]))
        out['targets'][str(pct)] = dict(**info, positive_clip_ids=np.flatnonzero(y).tolist(),
            inclusive_positives=inc['positives'], constant_AP=100*info['positives']/len(scores))
    return out


def bootstrap(values):
    v = np.asarray(values, dtype=float)
    if v.ndim != 1 or not len(v) or not np.isfinite(v).all():
        raise ValueError('Expected nonempty finite vector')
    rng = np.random.default_rng(42)
    draws = rng.integers(0, len(v), (10000, len(v)))
    return dict(mean=float(v.mean()), ci95=np.quantile(v[draws].mean(axis=1), [.025, .975]).tolist(),
                n=len(v), improved=int((v>1e-10).sum()), worse=int((v < -1e-10).sum()),
                unchanged=int((np.abs(v)<=1e-10).sum()))
