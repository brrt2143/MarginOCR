"""Selección y sugerencias de citas a partir de palabras OCR."""

from statistics import median

from .contract import Word
from .ocr import assign_line_ids


def _row_center(row: list[Word]) -> float:
    return median(word.bbox[1] + word.bbox[3] / 2 for word in row)


def _ordered_rows(words: list[Word]) -> list[list[Word]]:
    if any(word.line_id is None and word.ocr_line is None for word in words):
        assign_line_ids(words)
    lines = {}
    for word in words:
        key = ("ocr", word.ocr_line) if word.ocr_line is not None else ("geometry", word.line_id)
        lines.setdefault(key, []).append(word)
    return sorted(lines.values(), key=lambda row: (_row_center(row), min(word.bbox[0] for word in row)))


def _parallel_columns(
    rows: list[list[Word]], left: float, right: float, *, selected_lines: tuple[int, int] | None = None,
) -> bool:
    left_rows, right_rows = [], []
    for row in rows:
        if row[0].ocr_line is None:
            continue
        start = min(word.bbox[0] for word in row)
        end = max(word.bbox[0] + word.bbox[2] for word in row)
        y = _row_center(row)
        height = median(word.bbox[3] for word in row)
        if end <= left:
            left_rows.append((y, height))
        elif start >= right:
            right_rows.append((y, height))
        elif selected_lines is None or row[0].ocr_line in selected_lines:
            return False
    if min(len(left_rows), len(right_rows)) < 2:
        return False
    aligned_rows = sum(
        any(abs(left_y - right_y) <= max(left_height, right_height) / 2
            for right_y, right_height in right_rows)
        for left_y, left_height in left_rows
    )
    if aligned_rows >= 2:
        return True
    typical_height = median(height for _, height in left_rows + right_rows)
    overlap = min(left_rows[-1][0], right_rows[-1][0]) - max(left_rows[0][0], right_rows[0][0])
    return right - left >= typical_height * 0.65 and overlap >= typical_height


def bracket_words(words: list[Word], first_id: int, last_id: int, *, allow_reverse: bool = False) -> list[Word]:
    by_id = {word.id: word for word in words}
    if first_id not in by_id or last_id not in by_id:
        raise ValueError("Elige palabras reconocidas en esta fotografía.")
    first, last = by_id[first_id], by_id[last_id]
    if allow_reverse and first.id == last.id:
        return [first]
    ordered = _ordered_rows(words)
    positions = {word.id: (index, word.bbox[0]) for index, row in enumerate(ordered) for word in row}
    begin, end = positions[first.id], positions[last.id]
    if begin > end:
        if not allow_reverse:
            raise ValueError("El comienzo debe preceder al final en el orden de lectura.")
        first, last = last, first
        begin, end = end, begin

    selected_rows = ordered[begin[0]: end[0] + 1]
    band = [word for row in selected_rows for word in row]
    height = median(word.bbox[3] for word in band)
    gap = max(22, height * 1.65)
    top = _row_center(selected_rows[0]) - height / 2
    bottom = _row_center(selected_rows[-1]) + height / 2
    # Adjacent rows corroborate a gutter between OCR lines at the same height.
    # Spanning headings outside the selection are not part of the column pair.
    selected_lines = None
    if (len(selected_rows) == 2 and bottom - top <= height * 1.5
            and first.ocr_line is not None and last.ocr_line is not None):
        selected_lines = (first.ocr_line, last.ocr_line)
        top -= height * 2
        bottom += height * 2
    parallel_rows = [row for row in ordered if top <= _row_center(row) <= bottom]
    intervals = []
    for left, right in sorted((x, x + width) for x, _, width, _ in (word.bbox for word in band)):
        if not intervals:
            intervals.append([left, right])
            continue
        previous_end = intervals[-1][1]
        if left > previous_end + gap or (
            left > previous_end and _parallel_columns(parallel_rows, previous_end, left, selected_lines=selected_lines)
        ):
            intervals.append([left, right])
        else:
            intervals[-1][1] = max(previous_end, right)
    for left, right in intervals:
        if left <= first.bbox[0] <= right and left <= last.bbox[0] <= right:
            return sorted(
                (word for word in band if left <= word.bbox[0] <= right
                 and begin <= positions[word.id] <= end),
                key=lambda word: positions[word.id],
            )
    raise ValueError("Elige el comienzo y el final dentro de la misma columna de texto.")


def bracket_text(words: list[Word]) -> str:
    text = " ".join(word.text for word in words).strip()
    return text.removeprefix("[").removesuffix("]").strip()


def prepare_passage(words: list[Word], first: int, last: int, *, underline: bool) -> tuple[list[Word], str]:
    selected = bracket_words(words, first, last, allow_reverse=underline)
    text = " ".join(word.text for word in selected).strip() if underline else bracket_text(selected)
    if not text or len(text) > 8000:
        raise ValueError("Selecciona una cita de hasta 8000 caracteres.")
    return selected, text


def transcript_lines(words: list[Word]) -> list[str]:
    rows = _ordered_rows(words)
    # Los números nativos de renglón mantienen el orden de lectura entre columnas.
    if all(row[0].ocr_line is not None for row in rows):
        rows.sort(key=lambda row: row[0].ocr_line)
    return [" ".join(word.text for word in sorted(row, key=lambda word: word.bbox[0])) for row in rows]


def bracket_suggestions(words: list[Word]) -> list[list[Word]]:
    """Propone pares literales sencillos. La foto puede contener marcas que el OCR omita."""
    ordered = [word for row in _ordered_rows(words) for word in sorted(row, key=lambda w: w.bbox[0])]
    suggestions = []
    first = None
    depth = 0
    for index, word in enumerate(ordered):
        for offset, char in enumerate(word.text):
            if char == "[":
                if depth == 0 and offset == 0 and word.conf >= 70:
                    first = index
                else:
                    first = None
                depth += 1
            elif char == "]" and depth:
                depth -= 1
                if depth:
                    continue
                if first is not None and offset == len(word.text) - 1 and word.conf >= 70:
                    try:
                        selected = bracket_words(words, ordered[first].id, word.id)
                        inside = selected[1:] if selected[0].text == "[" else selected
                        if inside and inside[-1].text == "]":
                            inside = inside[:-1]
                        if inside and len(inside) < len(selected):
                            # Al guardar se usan las palabras interiores como extremos.
                            if bracket_words(words, inside[0].id, inside[-1].id) != inside:
                                continue
                    except ValueError:
                        pass
                    else:
                        if inside and median(item.conf for item in inside) >= 70 and 0 < len(bracket_text(inside)) <= 8000:
                            suggestions.append(inside)
                first = None
    return suggestions
