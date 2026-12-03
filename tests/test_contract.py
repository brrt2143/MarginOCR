from marginocr.contract import SCHEMA_VERSION, BookInfo, BookResult, PageResult, Region, Word
from marginocr.export_json import dump_book, load_book


def test_json_roundtrip(tmp_path):
    book = BookResult(
        book=BookInfo(id="demo", title="Demo", author="Ana"),
        pages=[
            PageResult(
                image_path="a.png",
                page_number=3,
                width=100,
                height=200,
                words=[Word(id=0, text="hola", bbox=(1, 2, 3, 4), conf=90.0, line_id=0)],
                regions=[
                    Region(
                        id="u-001",
                        kind="underline",
                        subtype="pencil",
                        bbox=(1, 2, 10, 3),
                        text="hola",
                        word_ids=[0],
                        confirmed=True,
                    )
                ],
            )
        ],
    )
    path = tmp_path / "book.json"
    dump_book(book, path)
    loaded = load_book(path)
    assert loaded.schema_version == SCHEMA_VERSION
    assert loaded.book.title == "Demo"
    assert loaded.pages[0].regions[0].subtype == "pencil"
    assert loaded.pages[0].words[0].text == "hola"
