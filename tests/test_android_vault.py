import pytest

from marginocr.review import END, START, merge_generated_note


def test_android_vault_keeps_notes_and_is_idempotent():
    before = f"# Edición manual\n\n{START}\nCita antigua.\n{END}\n\nComentario manual.\n"
    new = f"# Título generado\n\n{START}\nCita revisada.\n{END}\n"

    after = merge_generated_note(before, new)

    assert after == before.replace("Cita antigua.", "Cita revisada.")
    assert merge_generated_note(after, new) == after


def test_android_vault_refuses_album_collision():
    existing = "# Libro distinto\n"
    generated = f"marginocr_album_id: nuevo\n{START}\nPortada\n{END}\n"

    with pytest.raises(ValueError, match="otro álbum"):
        merge_generated_note(existing, generated)


@pytest.mark.parametrize("body", [f"{END}\n{START}", f"{START}\n{START}\n{END}", "Sin delimitadores"])
def test_android_vault_refuses_invalid_source(body):
    with pytest.raises(ValueError):
        merge_generated_note("Texto previo", body)
