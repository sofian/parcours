"""The handler interface every category's behavior plugs into (see
SPECS.md, "Category handlers" and its "Handler interface (draft)")."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from ..lookups import RESERVED_NAMES, lookup_index, lookup_target_values, lookup_value
from ..rates import RatesTable, convert_row, converted_field, has_amount, load_rates


@dataclass
class Match:
    existing_row_id: str
    kind: str  # "duplicate" | "related"
    reason: str


@dataclass
class HandlerContext:
    data_dir: Path


class CategoryHandler(ABC):
    """Generic behavior by default; a schema's `handler:` module provides
    a subclass for anything category-specific."""

    def __init__(self, schema, context: HandlerContext):
        self.schema = schema
        self.context = context

    def validate(self, entry: dict) -> list:
        """Handler-specific validation, beyond the common
        required/vocab/require_one_of/precision checks every category
        already gets from `core.validation.validate_common`."""
        return []

    def setup_warnings(self) -> list[str]:
        """One-time, repo-wide configuration problems (e.g. a citation
        export file that doesn't exist) — distinct from per-entry
        `validate()` issues. Surfaced once by `parco import`/`lint`
        callers instead of manifesting as a wall of identical per-row
        failures with no obvious common cause."""
        return []

    def derived_fields(self) -> list[str]:
        """Names of the read-only fields `derive()` adds to a row — values
        computed from elsewhere (e.g. a citation export), never stored in
        the CSV. `parco stats --by` accepts these alongside schema fields.
        Every category with an `amount` and a `currency` gets the amount
        in the report currency (e.g. `amount_cad`, see SPECS.md, "Currency
        conversion"); a subclass adds its own fields to these."""
        return self.computed_fields() + [lookup.name for lookup in self._active_lookups()]

    def computed_fields(self) -> list[str]:
        """The derived fields this handler computes itself (everything but
        lookups); a subclass adds its own. A lookup can't take one of
        these names (see `lookups.lookup_config_errors`)."""
        converted = self._converted_field()
        return [converted] if converted else []

    def _active_lookups(self) -> list:
        """The schema's lookups, minus any whose name another derived column
        already uses (lint reports those)."""
        taken = {*self.computed_fields(), *RESERVED_NAMES}
        return [lookup for lookup in self.schema.lookups if lookup.name not in taken]

    def derive(self, row: dict) -> dict:
        """The `derived_fields()` values for one row; a field with no value
        for this row is left out."""
        derived = {}
        converted = self._converted_field()
        if converted:
            value = convert_row(self.context.data_dir, self.schema, row, self._rates())
            if value is not None:
                derived[converted] = f"{value:.2f}"
        for lookup in self._active_lookups():
            value = lookup_value(self._lookup_index(lookup), row, lookup)
            if value is not None:
                derived[lookup.name] = value
        return derived

    def _lookup_index(self, lookup) -> dict[str, str]:
        cache = self.__dict__.setdefault("_lookup_indexes", {})
        if lookup.name not in cache:
            cache[lookup.name] = lookup_index(self.context.data_dir, lookup)
        return cache[lookup.name]

    def _converted_field(self) -> str | None:
        return converted_field(self.context.data_dir) if has_amount(self.schema) else None

    def _rates(self) -> RatesTable:
        if getattr(self, "_rates_table", None) is None:
            self._rates_table = load_rates(self.context.data_dir)
        return self._rates_table

    def derived_values(self, name: str) -> list[str]:
        """The values a derived field is expected to take, for completion
        and `parco schema` — empty when they can't be known in advance. A
        lookup offers its target field's vocab."""
        lookup = next((l for l in self.schema.lookups if l.name == name), None)
        if lookup is None:
            return []
        return lookup_target_values(self.context.data_dir, lookup)

    @abstractmethod
    def find_matches(self, entry: dict, existing: list[dict]) -> list[Match]:
        """Check `entry` against `existing` rows per the schema's own
        `dedup:` rules (or handler-specific logic, e.g. `publications`)."""


@runtime_checkable
class Citable(Protocol):
    def citation(self, key: str, style: str, lang: str) -> str: ...


@runtime_checkable
class Importable(Protocol):
    def plan_import(self, source, options): ...
