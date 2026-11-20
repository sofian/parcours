from parcours.cli.table import fit_rows, render_table


def test_fit_rows_untouched_without_max_width():
    rows = [{"id": "a1", "title": "x" * 200}]
    assert fit_rows(["id", "title"], rows, None) == rows


def test_fit_rows_untouched_when_it_already_fits():
    rows = [{"id": "a1", "title": "short"}]
    assert fit_rows(["id", "title"], rows, 80) == rows


def test_fit_rows_flattens_newlines():
    assert fit_rows(["note"], [{"note": "a\nb"}], None) == [{"note": "a b"}]


def test_fit_rows_shrinks_widest_column_with_ellipsis():
    rows = [{"id": "c9df82", "title": "Reshaping Real-time Digital Art Practices"}]
    fitted = fit_rows(["id", "title"], rows, 30)
    assert fitted[0]["id"] == "c9df82"
    assert fitted[0]["title"].endswith("…")
    assert len(render_table(["id", "title"], rows, 30).splitlines()[2]) <= 30


def test_fit_rows_never_shrinks_below_floor():
    rows = [{"id": "c9df82", "title": "long title here", "funder": "long funder"}]
    fitted = fit_rows(["id", "title", "funder"], rows, 5)
    assert len(fitted) == 1
    assert all(len(v) >= 3 for v in fitted[0].values())
