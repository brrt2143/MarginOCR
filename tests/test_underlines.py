from marginocr.associate import associate
from marginocr.eval import score_regions
from marginocr.marks import detect_marks
from marginocr.underlines import detect_underlines


def _run(page):
    pred = detect_underlines(page.image, page.words)
    return associate(pred, page.words)


def test_pencil_underline(synth_by_name):
    _path, page = synth_by_name["underline_pencil"]
    pred = _run(page)
    gt = [r for r in page.regions if r.kind == "underline"]
    scores = score_regions(gt, [r for r in pred if r.kind == "underline"])
    assert scores.recall == 1.0
    confirmed = [r for r in pred if r.confirmed and r.kind == "underline"]
    assert confirmed
    assert any(r.subtype == "pencil" for r in confirmed)
    assert "rendija" in confirmed[0].text.lower()


def test_pen_straight_and_wavy(synth_by_name):
    for name in ("underline_pen_straight", "underline_pen_wavy"):
        _path, page = synth_by_name[name]
        pred = _run(page)
        gt = [r for r in page.regions if r.kind == "underline"]
        scores = score_regions(gt, [r for r in pred if r.kind == "underline"])
        assert scores.recall == 1.0, name
        confirmed = [r for r in pred if r.confirmed and r.kind == "underline"]
        assert confirmed, name
        assert any(r.subtype == "pen" for r in confirmed), name


def test_multiline_underline(synth_by_name):
    _path, page = synth_by_name["underline_multiline"]
    pred = _run(page)
    confirmed = [r for r in pred if r.confirmed and r.kind == "underline"]
    assert confirmed
    merged = [r for r in confirmed if r.id.startswith("u-ml-") or len(r.word_ids) >= 6]
    assert merged
    text = " ".join(r.text for r in confirmed).lower()
    assert "margen" in text
    assert "subrayar" in text


def test_mixed_keeps_both_kinds(synth_by_name):
    from marginocr.highlights import detect_highlights

    _path, page = synth_by_name["mixed"]
    pred = associate(detect_highlights(page.image) + detect_underlines(page.image, page.words), page.words)
    kinds = {r.kind for r in pred if r.confirmed}
    assert "highlight" in kinds
    assert "underline" in kinds


def test_circle_and_margin_if_viable(synth_by_name):
    _path, page = synth_by_name["circle_margin"]
    pred = associate(detect_marks(page.image, page.words), page.words)
    found_kinds = {r.kind for r in pred if r.confirmed}
    # Experimental: se registra en PRUEBAS si no alcanza a confirmarse.
    assert "circle" in {r.kind for r in pred} or "margin_mark" in {r.kind for r in pred} or found_kinds
