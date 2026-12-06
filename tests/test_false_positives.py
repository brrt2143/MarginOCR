from marginocr.associate import associate
from marginocr.highlights import detect_highlights
from marginocr.marks import detect_marks
from marginocr.underlines import detect_underlines


def _confirmed(page):
    pred = associate(
        detect_highlights(page.image)
        + detect_underlines(page.image, page.words)
        + detect_marks(page.image, page.words),
        page.words,
    )
    return [r for r in pred if r.confirmed]


def _detect_all(page):
    """Regiones crudas de los tres detectores, confirmadas o no."""
    return (
        detect_highlights(page.image)
        + detect_underlines(page.image, page.words)
        + detect_marks(page.image, page.words)
    )


def test_unmarked_page_has_no_quotes(synth_by_name):
    _path, page = synth_by_name["no_marks"]
    assert _confirmed(page) == []


def test_table_is_not_quoted(synth_by_name):
    _path, page = synth_by_name["table_false_positive"]
    assert _confirmed(page) == []


def test_shadow_and_wrinkle_are_not_quoted(synth_by_name):
    _path, page = synth_by_name["shadow_wrinkle"]
    assert _confirmed(page) == []


def test_gutter_shadow_is_not_quoted(synth_by_name):
    _path, page = synth_by_name["gutter_shadow"]
    pred = _detect_all(page)
    assert not pred, f"la sombra del lomo no debe producir regiones: {pred}"


def test_diagonal_crease_is_not_quoted(synth_by_name):
    _path, page = synth_by_name["diagonal_crease"]
    pred = _detect_all(page)
    assert not pred, f"el pliegue no debe producir regiones: {pred}"


def test_flash_hotspot_is_not_quoted(synth_by_name):
    _path, page = synth_by_name["flash_hotspot"]
    pred = _detect_all(page)
    assert not pred, f"la quemadura de flash no debe producir regiones: {pred}"


def test_page_border_is_not_quoted(synth_by_name):
    _path, page = synth_by_name["page_border"]
    pred = _detect_all(page)
    assert not pred, f"el marco de la mesa no debe producir regiones: {pred}"
