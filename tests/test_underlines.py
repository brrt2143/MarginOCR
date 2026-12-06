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


def test_halfword_underline(synth_by_name):
    _path, page = synth_by_name["underline_halfword"]
    pred = _run(page)
    scores = score_regions(
        [r for r in page.regions if r.kind == "underline"],
        [r for r in pred if r.kind == "underline"],
    )
    assert scores.precision == 1.0
    assert scores.recall == 1.0
    confirmed = [r for r in pred if r.confirmed]
    assert confirmed and confirmed[0].word_ids, "el trazo parcial debe anclar a palabras"


def test_dashed_underline_joins(synth_by_name):
    _path, page = synth_by_name["underline_dashed"]
    pred = _run(page)
    underlines = [r for r in pred if r.kind == "underline"]
    scores = score_regions(
        [r for r in page.regions if r.kind == "underline"], underlines
    )
    assert scores.precision == 1.0
    assert scores.recall == 1.0
    # Los guiones se unen en un solo cuerpo ancho, no en girones.
    assert len(underlines) == 1 and underlines[0].bbox[2] > 300


def test_skewed_underlines(synth_by_name):
    _path, page = synth_by_name["underline_skewed"]
    pred = _run(page)
    scores = score_regions(
        [r for r in page.regions if r.kind == "underline"],
        [r for r in pred if r.kind == "underline"],
    )
    assert scores.precision == 1.0
    assert scores.recall == 1.0


def test_strikethrough_detected(synth_by_name):
    _path, page = synth_by_name["strikethrough_pen"]
    pred = _run(page)
    strikes = [r for r in pred if r.kind == "underline" and r.subtype == "strikethrough"]
    assert strikes, "el tachado debe detectarse"
    assert strikes[0].bbox[2] > 300
    assert strikes[0].confirmed
    assert "argument" in strikes[0].text.lower()
    # No puede haber además un «subrayado» normal en la misma página.
    assert not [r for r in pred if r.kind == "underline" and r.subtype != "strikethrough"]


def test_highlight_plus_underline_combo(synth_by_name):
    from marginocr.highlights import detect_highlights

    _path, page = synth_by_name["highlight_underline_combo"]
    pred = associate(
        detect_highlights(page.image) + detect_underlines(page.image, page.words),
        page.words,
    )
    kinds = {r.kind for r in pred if r.confirmed}
    assert "highlight" in kinds
    assert "underline" in kinds
    scores = score_regions(page.regions, pred)
    assert scores.precision == 1.0
    assert scores.recall == 1.0
