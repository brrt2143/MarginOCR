from marginocr.associate import associate
from marginocr.eval import score_regions
from marginocr.highlights import detect_highlights


def test_yellow_highlight(synth_by_name):
    _path, page = synth_by_name["highlight_yellow"]
    pred = associate(detect_highlights(page.image), page.words)
    gt = [r for r in page.regions if r.kind == "highlight"]
    scores = score_regions(gt, [r for r in pred if r.kind == "highlight"])
    assert scores.recall == 1.0
    assert scores.precision >= 0.5
    confirmed = [r for r in pred if r.confirmed]
    assert confirmed
    assert "rendija" in confirmed[0].text.lower()


def test_multiple_highlighter_colors(synth_by_name):
    _path, page = synth_by_name["highlight_colors"]
    pred = associate(detect_highlights(page.image), page.words)
    subtypes = {r.subtype for r in pred if r.kind == "highlight" and r.confirmed}
    assert {"green", "pink", "orange"} <= subtypes or len(subtypes) >= 2
    scores = score_regions(
        [r for r in page.regions if r.kind == "highlight"],
        [r for r in pred if r.kind == "highlight"],
    )
    assert scores.recall >= 0.66
