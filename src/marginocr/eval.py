"""Precisión y exhaustividad sobre regiones con referencia verificable."""

from __future__ import annotations

from dataclasses import dataclass

from .contract import Region
from .geometry import iou, x_overlap_ratio


@dataclass
class Scores:
    precision: float
    recall: float
    true_positives: int
    false_positives: int
    false_negatives: int
    gt: int
    pred: int


def _match_pair(gt: Region, pred: Region) -> bool:
    if gt.kind != pred.kind:
        return False
    if gt.kind == "underline":
        gy = gt.bbox[1] + gt.bbox[3] / 2
        py = pred.bbox[1] + pred.bbox[3] / 2
        return abs(gy - py) <= 10 and x_overlap_ratio(gt.bbox, pred.bbox) >= 0.4
    if gt.kind in {"circle", "margin_mark"}:
        return iou(gt.bbox, pred.bbox) >= 0.15 or x_overlap_ratio(gt.bbox, pred.bbox) >= 0.3
    return iou(gt.bbox, pred.bbox) >= 0.25


def score_regions(gt: list[Region], pred: list[Region]) -> Scores:
    used_pred: set[int] = set()
    tp = 0
    for g in gt:
        found = None
        for i, p in enumerate(pred):
            if i in used_pred:
                continue
            if _match_pair(g, p):
                found = i
                break
        if found is not None:
            used_pred.add(found)
            tp += 1
    fp = len(pred) - tp
    fn = len(gt) - tp
    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    return Scores(precision, recall, tp, fp, fn, len(gt), len(pred))


def format_scores(name: str, scores: Scores) -> str:
    return (
        f"{name}: P={scores.precision:.2f} R={scores.recall:.2f} "
        f"TP={scores.true_positives} FP={scores.false_positives} "
        f"FN={scores.false_negatives} GT={scores.gt} PRED={scores.pred}"
    )
