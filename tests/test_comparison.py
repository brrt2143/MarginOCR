"""Compara el estado previo (sin motor) con el detector actual sobre GT sintético."""

from marginocr.associate import associate
from marginocr.eval import score_regions
from marginocr.highlights import detect_highlights
from marginocr.underlines import detect_underlines


def test_underline_improves_on_empty_baseline(synth_by_name):
    names = [
        "underline_pencil",
        "underline_pen_straight",
        "underline_pen_wavy",
        "underline_multiline",
    ]
    gt_all = []
    pred_all = []
    for name in names:
        _path, page = synth_by_name[name]
        gt = [r for r in page.regions if r.kind == "underline"]
        pred = [r for r in associate(detect_underlines(page.image, page.words), page.words) if r.kind == "underline"]
        gt_all.extend(gt)
        pred_all.extend(pred)
    before = score_regions(gt_all, [])
    after = score_regions(gt_all, pred_all)
    assert before.recall == 0.0
    assert after.recall > before.recall
    assert after.recall >= 0.75
    assert after.precision >= 0.5


def test_highlight_improves_on_empty_baseline(synth_by_name):
    gt_all = []
    pred_all = []
    for name in ("highlight_yellow", "highlight_colors", "mixed"):
        _path, page = synth_by_name[name]
        gt = [r for r in page.regions if r.kind == "highlight"]
        pred = [r for r in associate(detect_highlights(page.image), page.words) if r.kind == "highlight"]
        gt_all.extend(gt)
        pred_all.extend(pred)
    before = score_regions(gt_all, [])
    after = score_regions(gt_all, pred_all)
    assert before.recall == 0.0
    assert after.recall >= 0.66
