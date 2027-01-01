"""Structured descriptions of the configured categories and their fields,
for discoverability: `parco schema`, `--help` epilogs, shell completion
and "did you mean" hints all draw on this one source (see SPECS.md,
"CLI" -> "Schema"). Core layer: no printing, no prompting."""

import difflib
from dataclasses import dataclass, field
from pathlib import Path

from .data import load_category_rows
from .keys import GIVEN
from .schema import CategorySchema

# Notes left while entering data — `--search` skips them (`parco query`
# can still search them).
UNSEARCHED_FIELDS = ("comment",)


@dataclass
class FieldInfo:
    name: str
    type: str = "string"
    required: bool = False
    required_unless: dict[str, str] | None = None
    generated: bool = False
    # Computed by the category's handler (e.g. a publication's `type` from
    # the citation export), never stored in the CSV.
    derived: bool = False
    vocab: str | None = None
    values: list[str] = field(default_factory=list)
    glossary: str | None = None
    precision: str | None = None
    help: str | None = None
    # Which command options accept this field, e.g. "--filter", "--by year".
    usages: list[str] = field(default_factory=list)


@dataclass
class CategoryInfo:
    name: str
    handler: str
    date_field: str | None
    fields: list[FieldInfo]
    require_one_of: list[list[str]]
    unsearched: list[str]
    # Where `id` comes from: "given" (typed by hand), key templates tried
    # in order, or None for random ids (see SPECS.md, "Keys").
    key: str | list[str] | None = None


@dataclass
class CategorySummary:
    name: str
    entries: int
    date_field: str | None


def _is_generated(schema: CategorySchema, spec) -> bool:
    """`id` can be typed as soon as the category has readable keys."""
    return spec.generated and not (spec.name == "id" and schema.key is not None)


def _usages(schema: CategorySchema, spec) -> list[str]:
    usages = ["--filter", "--order-by", "--by"]
    if spec.name == schema.default_date_field():
        usages += ["--by year", "--after/--before"]
    if not _is_generated(schema, spec):
        usages.append(f"add/edit --{spec.name}")
    return usages


def describe_category(
    schema: CategorySchema,
    vocab: dict[str, list[str]],
    derived_fields: list[str] = (),
    derived_values: dict[str, list[str]] | None = None,
) -> CategoryInfo:
    fields = [
        FieldInfo(
            name=spec.name,
            type=spec.type,
            required=spec.required or (spec.name == "id" and schema.key == GIVEN),
            required_unless=spec.required_unless,
            generated=_is_generated(schema, spec),
            vocab=spec.vocab,
            values=list(vocab.get(spec.vocab, [])) if spec.vocab else [],
            glossary=spec.glossary,
            precision=spec.precision,
            help=spec.help,
            usages=_usages(schema, spec),
        )
        for spec in schema.fields
    ]
    for name in derived_fields:
        if schema.get_field(name) is None:
            fields.append(FieldInfo(
                name=name, derived=True, values=list((derived_values or {}).get(name, [])),
                usages=["--filter", "--order-by", "--by"],
            ))

    return CategoryInfo(
        name=schema.name,
        handler=schema.handler,
        date_field=schema.default_date_field(),
        fields=fields,
        require_one_of=schema.require_one_of,
        unsearched=[name for name in UNSEARCHED_FIELDS if schema.get_field(name) is not None],
        key=schema.key,
    )


def category_summaries(data_dir: Path, schemas: dict[str, CategorySchema]) -> list[CategorySummary]:
    return [
        CategorySummary(
            name=name,
            entries=len(load_category_rows(data_dir, name)),
            date_field=schemas[name].default_date_field(),
        )
        for name in sorted(schemas)
    ]


def close_matches(name: str, choices: list[str]) -> list[str]:
    """Likely intended names for a mistyped one, best first."""
    return difflib.get_close_matches(name, choices, n=3, cutoff=0.6)
