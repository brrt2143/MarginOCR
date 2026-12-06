"""Asociación espacial de regiones con palabras OCR y agrupación multilínea."""

from __future__ import annotations

import numpy as np

from .contract import Region, Word
from .geometry import center, contains_point, intersection, x_overlap_ratio
from .ocr import assign_line_ids


PRIORITY = {"highlight": 0, "underline": 1, "circle": 2, "margin_mark": 3}


def associate(regions: list[Region], words: list[Word]) -> list[Region]:
    assign_line_ids(words)
    claimed: set[int] = set()
    highlight_claims: set[int] = set()
    ordered = sorted(regions, key=lambda r: (PRIORITY.get(r.kind, 9), -r.score, r.bbox[1]))
    for region in ordered:
        ids = _words_for(region, words)
        if region.kind == "highlight":
            ids = [i for i in ids if i not in highlight_claims]
            highlight_claims.update(ids)
        elif region.kind == "underline":
            # El subrayado-resaltado combinado es una marca legítima: el
            # subrayado no compite con los resaltados por sus palabras,
            # solo con otros subrayados (fragmentos de un mismo trazo).
            ids = [i for i in ids if i not in claimed]
        region.word_ids = ids
        region.text = _reading_order(ids, words)
        region.confirmed = bool(ids) and bool(region.text.strip())
        if region.confirmed and region.kind != "highlight":
            claimed.update(ids)
        elif region.kind in {"circle", "margin_mark"}:
            region.confirmed = bool(ids) and len(ids) <= 2 and bool(region.text.strip())
    return group_multiline(ordered, words)


def _words_for(region: Region, words: list[Word]) -> list[int]:
    if region.kind == "highlight":
        return _words_inside(region, words, min_overlap=0.35)
    if region.kind == "underline":
        if region.subtype == "strikethrough":
            return _words_crossed(region, words)
        return _words_above(region, words)
    if region.kind == "circle":
        inside = _words_inside(region, words, min_overlap=0.25)
        if 1 <= len(inside) <= 2:
            return inside
        return []
    return _margin_target(region, words)


def _words_crossed(region: Region, words: list[Word]) -> list[int]:
    """Palabras que el tachado atraviesa: su franja vertical corta la caja."""
    _rx, ry, _rw, rh = region.bbox
    cy = ry + rh / 2.0
    found: list[int] = []
    for word in words:
        _wx, wy, _ww, wh = word.bbox
        if not wy - 2 <= cy <= wy + wh + 2:
            continue
        if x_overlap_ratio(region.bbox, word.bbox) < 0.3:
            continue
        found.append(word.id)
    return found


def _words_inside(region: Region, words: list[Word], min_overlap: float) -> list[int]:
    found: list[int] = []
    rx, ry, rw, rh = region.bbox
    for word in words:
        inter = intersection(region.bbox, word.bbox)
        if inter is None:
            cx, cy = center(word.bbox)
            if contains_point(region.bbox, cx, cy):
                found.append(word.id)
            continue
        if (inter[2] * inter[3]) / max(word.bbox[2] * word.bbox[3], 1) >= min_overlap:
            found.append(word.id)
        elif ry <= center(word.bbox)[1] <= ry + rh and x_overlap_ratio(region.bbox, word.bbox) >= 0.5:
            found.append(word.id)
    return found


def _words_above(region: Region, words: list[Word]) -> list[int]:
    ux, uy, uw, uh = region.bbox
    line_y = uy + uh / 2.0
    found: list[int] = []
    for word in words:
        _wx, wy, ww, wh = word.bbox
        bottom = wy + wh
        if bottom > line_y + max(3, uh):
            continue
        gap = line_y - bottom
        if gap < -2 or gap > max(14, wh * 0.9):
            continue
        if x_overlap_ratio(region.bbox, word.bbox) < 0.25:
            continue
        found.append(word.id)
    return found


def _nearest_word(region: Region, words: list[Word]) -> list[int]:
    if not words:
        return []
    cx, cy = center(region.bbox)
    best = min(words, key=lambda w: (center(w.bbox)[0] - cx) ** 2 + (center(w.bbox)[1] - cy) ** 2)
    dist = abs(center(best.bbox)[0] - cx) + abs(center(best.bbox)[1] - cy)
    if dist > max(region.bbox[2], region.bbox[3]) * 2.5:
        return []
    return [best.id]


def _margin_target(region: Region, words: list[Word]) -> list[int]:
    if not words:
        return []
    cx, cy = center(region.bbox)
    same_band = [w for w in words if abs(center(w.bbox)[1] - cy) <= max(18, w.bbox[3])]
    pool = same_band or words
    if cx < 0.5 * max(w.bbox[0] + w.bbox[2] for w in words):
        target = min(pool, key=lambda w: (abs(center(w.bbox)[1] - cy), w.bbox[0]))
    else:
        target = min(pool, key=lambda w: (abs(center(w.bbox)[1] - cy), -w.bbox[0]))
    return [target.id]


def _reading_order(ids: list[int], words: list[Word]) -> str:
    by_id = {w.id: w for w in words}
    chosen = [by_id[i] for i in ids if i in by_id]
    chosen.sort(key=lambda w: (w.line_id if w.line_id is not None else w.bbox[1], w.bbox[0]))
    return " ".join(w.text for w in chosen)


def group_multiline(regions: list[Region], words: list[Word]) -> list[Region]:
    underlines = [r for r in regions if r.kind == "underline"]
    others = [r for r in regions if r.kind != "underline"]
    if len(underlines) < 2:
        return regions
    heights = [w.bbox[3] for w in words] or [20]
    line_h = float(np.median(heights))
    underlines.sort(key=lambda r: r.bbox[1])
    used = [False] * len(underlines)
    grouped: list[Region] = []
    gid = 1
    for i, current in enumerate(underlines):
        if used[i]:
            continue
        cluster = [current]
        used[i] = True
        last = current
        for j in range(i + 1, len(underlines)):
            cand = underlines[j]
            if used[j]:
                continue
            dy = cand.bbox[1] - (last.bbox[1] + last.bbox[3])
            if dy > line_h * 1.7:
                break
            if x_overlap_ratio(last.bbox, cand.bbox) < 0.35:
                continue
            used[j] = True
            cluster.append(cand)
            last = cand
        if len(cluster) == 1:
            grouped.append(current)
            continue
        xs = [c.bbox[0] for c in cluster] + [c.bbox[0] + c.bbox[2] for c in cluster]
        ys = [c.bbox[1] for c in cluster]
        ye = [c.bbox[1] + c.bbox[3] for c in cluster]
        word_ids: list[int] = []
        for c in cluster:
            word_ids.extend(c.word_ids)
        # Incluye palabras de líneas intermedias cubiertas por el bloque.
        top = min(ys)
        bottom = max(ye) + int(line_h)
        left, right = min(xs), max(xs)
        for word in words:
            cy = center(word.bbox)[1]
            if top - line_h * 0.2 <= cy <= bottom and word.bbox[0] >= left - 8 and word.bbox[0] <= right:
                if word.id not in word_ids:
                    word_ids.append(word.id)
        subtypes = {c.subtype for c in cluster}
        subtype = cluster[0].subtype if len(subtypes) == 1 else "mixed"
        merged = Region(
            id=f"u-ml-{gid:03d}",
            kind="underline",
            subtype=subtype,
            bbox=(left, min(ys), right - left, max(ye) - min(ys)),
            polygon=[[left, min(ys)], [right, max(ye)]],
            score=max(c.score for c in cluster),
            word_ids=word_ids,
            text=_reading_order(word_ids, words),
            confirmed=bool(word_ids),
        )
        gid += 1
        grouped.append(merged)
    return others + grouped
