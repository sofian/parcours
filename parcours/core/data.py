"""Reads a category's CSV via DuckDB — "SQL queries run directly on CSVs,
no import step" (SPECS.md, "Architecture overview"). Every column loads
as a string (`ALL_VARCHAR`), matching the validation/handler code, which
expects string values throughout."""

from pathlib import Path

import duckdb

from .text import fold

CATEGORY_ENTRIES_DIR = "entries"


def category_csv_path(data_dir: Path, category_name: str) -> Path:
    """The single source of truth for where a category's CSV lives (see
    SPECS.md, "Data layer" — every category CSV plus translations.csv
    lives under `entries/`, grouped apart from repo-root config and the
    `categories/` schema definitions)."""
    return data_dir / CATEGORY_ENTRIES_DIR / f"{category_name}.csv"


def load_category_rows(data_dir: Path, category_name: str) -> list[dict]:
    csv_path = category_csv_path(data_dir, category_name)
    if not csv_path.is_file():
        return []

    connection = duckdb.connect(database=":memory:")
    try:
        result = connection.execute(
            "SELECT * FROM read_csv_auto(?, ALL_VARCHAR=TRUE)", [str(csv_path)]
        )
        columns = [description[0] for description in result.description]
        return [dict(zip(columns, row)) for row in result.fetchall()]
    finally:
        connection.close()


def query_category_rows(
    data_dir: Path,
    category_name: str,
    filters: dict[str, list[str]] | None = None,
    order_by: str | None = None,
    limit: int | None = None,
    date_range: tuple[str, str | None, str | None] | None = None,
    defaults: dict[str, str] | None = None,
) -> list[dict]:
    """`defaults` maps a field to the value a blank cell stands for, so a
    filter on that value also matches blank cells. Filters ignore case
    and accents."""
    csv_path = category_csv_path(data_dir, category_name)
    if not csv_path.is_file():
        return []

    query = "SELECT * FROM read_csv_auto(?, ALL_VARCHAR=TRUE)"
    params: list = [str(csv_path)]
    clauses: list[str] = []

    if filters:
        for field_name, allowed_values in filters.items():
            # A profile's `filter` is "simple key→value" — a scalar would
            # otherwise be iterated character-by-character below.
            if not isinstance(allowed_values, (list, tuple)):
                allowed_values = [allowed_values]
            column = f'"{field_name}"'
            if defaults and field_name in defaults:
                column = f"COALESCE(NULLIF(TRIM({column}), ''), ?)"
                params.append(defaults[field_name])
            clauses.append(f"{column} IN (SELECT unnest(?))")
            params.append(_stored_spellings(csv_path, field_name, allowed_values, (defaults or {}).get(field_name)))

    if date_range:
        date_field, after, before = date_range
        if after is not None:
            clauses.append(f'"{date_field}" >= ?')
            params.append(after)
        if before is not None:
            clauses.append(f'"{date_field}" <= ?')
            params.append(before)

    if clauses:
        query += " WHERE " + " AND ".join(clauses)

    if order_by:
        # Comma-separated keys, e.g. "weight desc, date desc" (SPECS.md,
        # `weight`). Every column loads as text, so a column sorts by
        # numeric value when all its values are numbers — "10" after "9"
        # for `weight` — and otherwise as text, which keeps ISO partial
        # dates in order even where a year-only date looks numeric.
        terms = []
        for key in order_by.split(","):
            parts = key.split()
            if not parts:
                continue
            field_name = parts[0]
            direction_str = parts[1] if len(parts) > 1 else ""
            direction = direction_str.upper() if direction_str else "ASC"
            if direction not in ("ASC", "DESC"):
                raise ValueError(
                    f"Invalid order_by direction '{direction_str}' for category '{category_name}' "
                    "(expected 'asc' or 'desc')"
                )
            not_numeric = f'COUNT(*) FILTER (WHERE "{field_name}" IS NOT NULL AND TRY_CAST("{field_name}" AS DOUBLE) IS NULL) OVER ()'
            terms.append(f'CASE WHEN {not_numeric} = 0 THEN TRY_CAST("{field_name}" AS DOUBLE) END {direction} NULLS LAST')
            terms.append(f'"{field_name}" {direction} NULLS LAST')
        query += " ORDER BY " + ", ".join(terms)

    if limit is not None:
        query += " LIMIT ?"
        params.append(limit)

    connection = duckdb.connect(database=":memory:")
    try:
        try:
            result = connection.execute(query, params)
        except duckdb.BinderException as exc:
            raise ValueError(
                f"Invalid filter/order_by field for category '{category_name}': {exc}"
            ) from exc
        columns = [description[0] for description in result.description]
        return [dict(zip(columns, row)) for row in result.fetchall()]
    finally:
        connection.close()


def _stored_spellings(csv_path: Path, field_name: str, wanted: list, default: str | None) -> list[str]:
    """The values of a column that are `wanted` ones but for case and
    accents. An unknown column has none: the query itself reports it."""
    wanted = {fold(str(value)) for value in wanted}
    connection = duckdb.connect(database=":memory:")
    try:
        rows = connection.execute(
            f'SELECT DISTINCT "{field_name}" FROM read_csv_auto(?, ALL_VARCHAR=TRUE)', [str(csv_path)]).fetchall()
    except duckdb.BinderException:
        rows = []
    finally:
        connection.close()
    return [value for value in {default, *(value for value, in rows)} if value is not None and fold(value) in wanted]


class NotASelectQuery(Exception):
    """Raised by run_select_query when given SQL that isn't a read-only
    SELECT (or WITH ... SELECT) statement. `parco query` never mutates
    data — that stays exclusively through add/edit/delete, which
    auto-commit to git; an ad-hoc write here would touch a CSV with no
    git-history undo path."""


def run_select_query(data_dir: Path, sql: str) -> tuple[list[str], list[dict]]:
    """Runs a read-only SQL query against every category CSV in
    `data_dir`, each registered as a view named after its category
    (e.g. `FROM publications`, matching how every example in this
    project's own docs already writes it) — no `.csv` suffix, no
    quoting, and ALL_VARCHAR-typed like every other read path in this
    codebase."""
    connection = duckdb.connect(database=":memory:")
    try:
        # A naive "does the string start with select/with, and does it
        # contain a semicolon" check was tried and replaced: it let
        # "WITH x AS (SELECT 1) DELETE FROM widgets WHERE id='w1'" through
        # (first word "with", no `;`) even though DuckDB parses it as a
        # DELETE statement, not a SELECT — verified live. It also
        # falsely rejected a harmless `;` inside a string literal or SQL
        # comment (e.g. `SELECT 'a;b'`). `extract_statements` is a real
        # parse (verified: it does NOT require the referenced tables/
        # views to exist yet, so this runs before the views below are
        # created) that reports the true statement count and each
        # statement's real type — one mechanism replaces both ad-hoc
        # string checks and closes the false negative and both false
        # positives at once.
        try:
            statements = connection.extract_statements(sql)
        except duckdb.Error as exc:
            raise NotASelectQuery(f"Could not parse query: {exc}") from exc

        if len(statements) != 1:
            raise NotASelectQuery(
                f"Only a single SELECT (or WITH ... SELECT) statement is allowed, "
                f"got {len(statements)} statements"
            )
        if statements[0].type != duckdb.StatementType.SELECT:
            raise NotASelectQuery(
                "Only SELECT (or WITH ... SELECT) queries are allowed, got a "
                f"{statements[0].type} statement"
            )

        money_views = _money_view_specs(data_dir)
        schemas = _schemas_or_empty(data_dir)
        if money_views:
            _create_rates_table(connection, data_dir)
        for csv_path in sorted((data_dir / CATEGORY_ENTRIES_DIR).glob("*.csv")):
            category_name = csv_path.stem.replace('"', '""')
            escaped_path = str(csv_path).replace("'", "''")
            source = f"read_csv_auto('{escaped_path}', ALL_VARCHAR=TRUE)"
            if csv_path.stem in money_views:
                select = _converted_select(source, *money_views[csv_path.stem])
            else:
                select = f"SELECT * FROM {source}"
            if csv_path.stem in schemas and schemas[csv_path.stem].lookups:
                computed = [money_views[csv_path.stem][3]] if csv_path.stem in money_views else []
                select = _lookup_select(connection, data_dir, select, schemas, schemas[csv_path.stem], computed)
            connection.execute(f'CREATE VIEW "{category_name}" AS {select}')

        try:
            result = connection.execute(sql)
        except duckdb.Error as exc:
            raise ValueError(f"Query failed: {exc}") from exc

        columns = [description[0] for description in result.description]
        rows = [dict(zip(columns, row)) for row in result.fetchall()]
        return columns, rows
    finally:
        connection.close()


def _schemas_or_empty(data_dir: Path) -> dict:
    from .schema import SchemaError, load_all_schemas

    try:
        return load_all_schemas(data_dir / "categories")
    except (OSError, SchemaError, KeyError, TypeError):
        return {}


def _sql_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _lookup_select(connection, data_dir: Path, inner: str, schemas: dict, schema, computed: list[str]) -> str:
    """`inner`'s rows plus one column per lookup: the target field of the
    first target row whose `id` equals the `match` value, ignoring case and
    outer spaces, the same rule as `lookups.lookup_index`. A misconfigured
    lookup (lint reports it) adds no column; a target that can't be read,
    or rows with no `match` column, give a NULL one, without affecting
    other lookups."""
    from .lookups import KEY_FIELD, lookup_config_errors

    broken = {name for name, _ in lookup_config_errors(schemas, schema, computed)}
    columns, joins = [], []
    for i, lookup in enumerate(schema.lookups):
        if lookup.name in broken:
            continue
        name = _sql_identifier(lookup.name)
        target_csv = category_csv_path(data_dir, lookup.table)
        target = f"read_csv_auto({_sql_literal(str(target_csv))}, ALL_VARCHAR=TRUE)"
        key, field = _sql_identifier(KEY_FIELD), _sql_identifier(lookup.field)
        match = _sql_identifier(lookup.match)
        if not (target_csv.is_file()
                and _selects(connection, f"SELECT {key}, {field} FROM {target}")
                and _selects(connection, f"SELECT {match} FROM ({inner})")):
            columns.append(f"NULL AS {name}")
            continue
        alias = f"_parco_l{i}"
        columns.append(f"NULLIF({alias}._v, '') AS {name}")
        joins.append(f"""
        LEFT JOIN (
            SELECT lower(trim({key})) AS _k, {field} AS _v
            FROM (SELECT *, row_number() OVER () AS _parco_n FROM {target})
            WHERE trim({key}) <> ''
            QUALIFY row_number() OVER (PARTITION BY lower(trim({key})) ORDER BY _parco_n) = 1
        ) {alias} ON {alias}._k = lower(trim(_parco_src.{match}))""")
    if not columns:
        return inner
    return f"SELECT _parco_src.*, {', '.join(columns)} FROM ({inner}) _parco_src" + "".join(joins)


def _selects(connection, sql: str) -> bool:
    """Whether `sql` binds (e.g. its CSV is readable and has the columns)."""
    try:
        connection.execute(f"SELECT * FROM ({sql}) LIMIT 0")
        return True
    except duckdb.Error:
        return False


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _money_view_specs(data_dir: Path) -> dict[str, tuple[str, str, str, str]]:
    """{category: (date field, default currency, report currency, column)}
    for every category with an amount to convert (see SPECS.md, "Currency
    conversion"). Empty when there's no report currency, or the schemas
    can't be read — a query then just sees the plain CSV columns."""
    from .rates import converted_field, default_currency, has_amount, report_currency
    from .schema import load_all_schemas

    report, column = report_currency(data_dir), converted_field(data_dir)
    if not report:
        return {}
    try:
        schemas = load_all_schemas(data_dir / "categories")
    except Exception:
        return {}
    default = default_currency(data_dir) or report
    return {
        name: (schema.default_date_field(), default, report, column)
        for name, schema in schemas.items()
        if has_amount(schema) and schema.default_date_field() and schema.get_field(column) is None
    }


def _create_rates_table(connection, data_dir: Path) -> None:
    from .rates import rates_csv_path

    connection.execute('CREATE TABLE _parco_rates (month VARCHAR, "to" VARCHAR, rate DOUBLE)')
    path = rates_csv_path(data_dir)
    if path.is_file():
        connection.execute(
            "INSERT INTO _parco_rates SELECT month, \"to\", CAST(rate AS DOUBLE) "
            "FROM read_csv_auto(?, ALL_VARCHAR=TRUE) WHERE \"from\" = 'EUR'", [str(path)],
        )


def _converted_select(source: str, date_field: str, default: str, report: str, column: str) -> str:
    """The category's rows plus `column` (e.g. `amount_cad`): the amount
    converted at its date's month (January for a year-only date) through
    the EUR rates — the same rule as `rates.convert_row`, as a join."""
    date_col = f'"{date_field}"'
    rep = _sql_literal(report)
    return f"""
        WITH src AS (
            SELECT *,
                CASE WHEN length({date_col}) >= 7 THEN substr({date_col}, 1, 7)
                     WHEN length({date_col}) = 4 THEN {date_col} || '-01' END AS _parco_month,
                upper(COALESCE(NULLIF(trim(currency), ''), {_sql_literal(default)})) AS _parco_currency,
                TRY_CAST(amount AS DOUBLE) AS _parco_amount
            FROM {source}
        )
        SELECT src.* EXCLUDE (_parco_month, _parco_currency, _parco_amount),
            CASE
                WHEN _parco_amount IS NULL OR _parco_month IS NULL THEN NULL
                WHEN _parco_currency = {rep} THEN _parco_amount
                ELSE round(
                    _parco_amount
                    / (CASE WHEN _parco_currency = 'EUR' THEN 1.0 ELSE rate_from.rate END)
                    * (CASE WHEN {rep} = 'EUR' THEN 1.0 ELSE rate_to.rate END), 2)
            END AS "{column}"
        FROM src
        LEFT JOIN _parco_rates rate_from ON rate_from.month = _parco_month AND rate_from."to" = _parco_currency
        LEFT JOIN _parco_rates rate_to ON rate_to.month = _parco_month AND rate_to."to" = {rep}
    """


def filter_rows(rows: list[dict], filters: dict[str, list[str]]) -> list[dict]:
    """In-Python counterpart of `query_category_rows`' `filters`, for
    fields that only exist once rows are merged with derived values (e.g.
    a publication's `type`), so DuckDB can't filter on them."""
    wanted = {name: {fold(value) for value in values} for name, values in filters.items()}
    return [
        row for row in rows
        if all(fold(row.get(name)) in wanted[name] for name in filters)
    ]


def format_table(columns: list[str], rows: list[dict]) -> str:
    """Plain column-aligned text — no DuckDB/relation dependency, so
    this works regardless of when the connection that produced `rows`
    was closed."""
    if not rows:
        return "(no rows)"

    widths = [
        max(len(col), max((len(str(row.get(col, ""))) for row in rows), default=0))
        for col in columns
    ]

    def _format_row(values) -> str:
        return " | ".join(str(v).ljust(w) for v, w in zip(values, widths))

    lines = [_format_row(columns), "-+-".join("-" * w for w in widths)]
    for row in rows:
        lines.append(_format_row([row.get(col, "") for col in columns]))
    return "\n".join(lines)
