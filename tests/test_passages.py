import pytest

from marginocr.contract import Word
from marginocr.passages import bracket_suggestions, bracket_text, bracket_words
from marginocr.pipeline import _sideways_direction


def test_delimited_passage_uses_layout_and_keeps_out_the_other_page():
    # OCR devolvió los bloques en un orden distinto al orden vertical.
    words = [
        Word(0, "cierre", (337, 48, 29, 16), 99, 1),
        Word(1, "aparte", (85, 12, 40, 16), 99, 0),
        Word(2, "principio", (300, 12, 56, 16), 99, 0),
        Word(3, "interno", (368, 12, 46, 16), 99, 0),
        Word(4, "último", (296, 48, 32, 16), 99, 1),
        Word(5, "resto", (378, 48, 32, 16), 99, 1),
    ]
    assert [word.id for word in bracket_words(words, 2, 0)] == [2, 3, 4, 0]
    with pytest.raises(ValueError, match="misma columna"):
        bracket_words(words, 1, 0)


def test_delimited_passage_excludes_parallel_ocr_rows_at_a_narrow_gutter():
    words = [
        Word(0, "apertura", (5, 10, 60, 20), 99, 0, 0),
        Word(1, "espacio", (79, 10, 30, 20), 99, 0, 0),
        Word(2, "otra", (134, 10, 145, 20), 99, 0, 1),
        Word(3, "mitad", (5, 50, 49, 20), 99, 1, 2),
        Word(4, "columna", (134, 50, 145, 20), 99, 1, 3),
        Word(5, "cierre", (5, 90, 54, 20), 99, 2, 4),
        Word(6, "ajena", (134, 90, 145, 20), 99, 2, 5),
    ]

    assert [word.id for word in bracket_words(words, 0, 5)] == [0, 1, 3, 5]
    assert [word.id for word in bracket_words(words[:5], 0, 3)] == [0, 1, 3]
    with pytest.raises(ValueError, match="misma columna"):
        bracket_words(words, 0, 6)


def test_delimited_passage_excludes_staggered_columns():
    words = [
        Word(0, "[Apertura", (5, 10, 90, 20), 99, ocr_line=0),
        Word(1, "ajena", (119, 32, 50, 20), 99, ocr_line=1),
        Word(2, "interior", (5, 50, 90, 20), 99, ocr_line=2),
        Word(3, "otra", (119, 72, 50, 20), 99, ocr_line=3),
        Word(4, "conclusión.]", (5, 90, 90, 20), 99, ocr_line=4),
    ]
    assert [word.id for word in bracket_words(words, 0, 4)] == [0, 2, 4]
    selected, = bracket_suggestions(words)
    assert bracket_text(selected) == "Apertura interior conclusión."


def test_bracket_suggestions_accept_attached_separate_and_single_word_marks():
    entries = ("[", "Una", "frase.]", "[Otra]", "[Otro", "final.", "]")
    words = [Word(50 - i, text, (10 + i * 100, 10, 90, 20), 99, ocr_line=0)
             for i, text in enumerate(entries)]
    ranges = bracket_suggestions(words[::-1])
    assert [[word.id for word in section] for section in ranges] == [[49, 48], [47], [46, 45]]
    assert [bracket_text(section) for section in ranges] == ["Una frase.", "Otra", "Otro final."]


def test_bracket_suggestions_reject_standalone_marker_in_a_different_column():
    words = [
        Word(0, "[", (10, 10, 8, 18), 99, ocr_line=0),
        Word(1, "Columna", (150, 10, 60, 18), 99, ocr_line=1),
        Word(2, "ajena.]", (225, 10, 54, 18), 99, ocr_line=1),
    ]
    assert bracket_suggestions(words) == []


@pytest.mark.parametrize(("entries", "confidence"), [
    (("texto", "suelto"), 99),
    (("(texto", "entre", "paréntesis)"), 99),
    (("[apertura", "sin", "final"), 99),
    (("[una", "[cita]", "anidada]"), 99),
    (("[", "]"), 99),
    (("texto[adjunto", "dudoso.]"), 99),
    (("[RUL", "T9", "Opo]"), 64),
])
def test_bracket_suggestions_skip_ambiguous_markers(entries, confidence):
    words = [Word(i, text, (10 + i * 100, 10, 90, 20), confidence, ocr_line=0)
             for i, text in enumerate(entries)]
    assert bracket_suggestions(words) == []


@pytest.mark.parametrize("direction", (1, -1))
def test_orientation_looks_at_the_order_of_vertical_words(direction):
    words = [Word(i, "Palabra", (10, 50 * y, 12, 38), 95)
             for i, y in enumerate(range(14) if direction > 0 else reversed(range(14)))]
    assert _sideways_direction(words) == direction


def test_middle_line_of_parallel_columns_rejects_gutter_crossing():
    # Tres renglones visuales con dos columnas de dos palabras. La línea
    # central seleccionada sola no demuestra dos columnas: el vecindario
    # cercano debe corroborar el medianil y rechazar el cruce.
    words = []
    for row in range(3):
        for column, start in enumerate((10, 130)):
            for index in range(2):
                words.append(Word(
                    len(words), f"c{column}r{row}w{index}",
                    (start + index * 55, 20 + row * 36, 50, 20), 95,
                    ocr_line=column * 3 + row,
                ))
    with pytest.raises(ValueError, match="misma columna"):
        bracket_words(words, 5, 6, allow_reverse=True)
    with pytest.raises(ValueError, match="misma columna"):
        bracket_words(words, 6, 5, allow_reverse=True)
    assert [word.id for word in bracket_words(words, 5, 4, allow_reverse=True)] == [4, 5]
    assert [word.id for word in bracket_words(words, 6, 7, allow_reverse=True)] == [6, 7]
    # Un par partido por el OCR y aislado, sin renglones que corroboren,
    # no debe declarar un medianil: el cruce del hueco sigue funcionando.
    assert [word.id for word in bracket_words(words[4:8], 5, 6, allow_reverse=True)] == [5, 6]


def test_heading_does_not_hide_gutter_crossing_in_first_body_line():
    words = [
        Word(0, "Título", (10, 0, 225, 20), 95, ocr_line=0),
        Word(1, "Empieza", (10, 36, 105, 20), 95, ocr_line=1),
        Word(2, "Ajena", (130, 36, 105, 20), 95, ocr_line=4),
        Word(3, "Continúa", (10, 72, 105, 20), 95, ocr_line=2),
        Word(4, "Distinta", (130, 72, 105, 20), 95, ocr_line=5),
    ]
    for first, last in ((1, 2), (2, 1)):
        with pytest.raises(ValueError, match="misma columna"):
            bracket_words(words, first, last, allow_reverse=True)
    assert [word.id for word in bracket_words(words, 0, 1)] == [0, 1]
