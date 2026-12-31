"""The full-screen form `parco add` and `parco edit` open (see SPECS.md,
"Data entry"). Imported only by those two, so that Textual never slows
the other commands down. The rules are the core's: this shows them."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from textual import on, work
from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Collapsible, Footer, Label, Static
from textual.widgets._collapsible import CollapsibleTitle

from ..core.dates import date_format_hint
from ..core.draft import check_draft
from ..core.handlers.base import CategoryHandler
from ..core.keys import KeySettings
from ..core.schema import CategorySchema, FieldSpec
from ..core.suggest import KnownValues, filled_value, similar
from .form_widgets import (
    YES_NO, Ask, Choice, Done, Edited, FieldRow, LongText, SuggestionList, TextField, ValuesField, control_value,
)


@dataclass
class FormContext:
    data_dir: Path
    schema: CategorySchema
    schemas: dict[str, CategorySchema]
    vocab: dict[str, list[str]]
    handler: CategoryHandler
    settings: KeySettings
    rows: list[dict]


@dataclass
class FormResult:
    key: str | None  # None for a category without `key:`
    values: dict[str, str]


class Body(VerticalScroll, can_focus=False, inherit_bindings=False):
    """The fields. The arrows are left to the form."""


class EntryForm(App[FormResult | None]):
    """`original` is the entry being edited, None for a new one. `save`
    writes the result and returns a message if it couldn't."""

    ENABLE_COMMAND_PALETTE = False
    CSS = """
    #head { height: 1; background: $primary; color: $text; padding: 0 1; }
    #title { width: 1fr; }
    #key { width: auto; text-style: bold; }
    #body { padding: 1 1 0 1; }
    .row { height: auto; }
    .name { width: 20; padding: 0 1 0 0; }
    .field { width: 1fr; height: auto; }
    .note { height: auto; width: 1fr; color: $warning; display: none; }
    .note.error { color: $error; }
    Input, Input:focus { border: none; height: 1; padding: 0 1; background: $surface; }
    LongText, LongText:focus { border: none; height: auto; max-height: 4; padding: 0 1; background: $surface; }
    Select { height: auto; }
    SelectCurrent, Select:focus > SelectCurrent { border: none; height: 1; padding: 0 1; background: $surface; }
    .row:even Input, .row:even LongText, .row:even SelectCurrent { background: $panel; }
    .row Input:focus, .row LongText:focus, .row Select:focus > SelectCurrent { background: $primary 30%; }
    SuggestionList, SuggestionList:focus {
        display: none; overlay: screen; constrain: none inflect; width: 1fr; height: auto; max-height: 10;
        border: round $primary; padding: 0 1; background: $panel;
    }
    ValuesField, .items { height: auto; }
    .item { width: auto; padding: 0 1; background: $secondary 40%; }
    Collapsible { padding: 0; margin: 1 0 0 0; border: none; background: $background; }
    Collapsible Contents { padding: 0; }
    #status { height: auto; max-height: 3; padding: 0 1; background: $panel; color: $warning; }
    #status.error { color: $error; }
    Ask { align: center middle; }
    #ask { width: 64; max-width: 100%; height: auto; padding: 1 2; background: $panel; border: round $primary; }
    #ask Label { width: 1fr; height: auto; }
    #ask Horizontal { height: auto; margin-top: 1; }
    #ask Button { margin-right: 2; }
    """
    BINDINGS = [
        Binding("down", "move(1)", "Fields", key_display="↑↓"),
        Binding("up", "move(-1)", show=False),
        Binding("tab", "move(1)", show=False),
        Binding("shift+tab", "move(-1)", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("ctrl+s", "save", "Save", priority=True),
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+q", "cancel", show=False, priority=True),
    ]

    def __init__(
        self, context: FormContext, prefill: dict[str, str], original: dict | None = None,
        save: Callable[[FormResult], str | None] | None = None,
    ):
        super().__init__()
        self.context = context
        self._original = original
        self._save = save
        self._fields = self._ordered_fields()
        self._start = {spec.name: self._start_value(spec, prefill) for spec in self._fields}
        self._last = dict(self._start)      # values already dealt with
        self._flagged: set[str] = set()     # fields left at least once: their problems show
        self._filled: dict[str, str] = {}   # what `fill_from` put in a field
        self._by_hand: set[str] = set()     # `fill_from` fields the user took over
        self._known = KnownValues(context.data_dir, context.schemas)
        self._similar: dict[tuple[str, str], str] = {}

    # --- Building the form ---------------------------------------------------

    def _ordered_fields(self) -> list[FieldSpec]:
        fields = [spec for spec in self.context.schema.fields if not spec.generated]
        return sorted(fields, key=lambda spec: spec.language_of is None)   # the language first

    def _start_value(self, spec: FieldSpec, prefill: dict) -> str:
        value = prefill.get(spec.name) or ""
        return value or ("" if self._original is not None else self._default(spec))

    def _default(self, spec: FieldSpec) -> str:
        """`default:` preselects a list's choice on a new entry. A `$`
        default stands for a setting resolved elsewhere."""
        listed = spec.vocab and spec.default in self.context.vocab.get(spec.vocab, [])
        return spec.default if listed else ""

    def _control(self, spec: FieldSpec):
        value = self._start[spec.name]
        if spec.vocab:
            options = [(choice, choice) for choice in map(str, self.context.vocab.get(spec.vocab, []))]
            return Choice(spec.name, options, value, spec.required)
        if spec.type == "bool":
            return Choice(spec.name, YES_NO, value, spec.required)
        if spec.type == "text":
            return LongText(spec.name, value)
        known = self._known.values(self.context.schema, spec.name)
        if spec.type == "person_list" or spec.titles_in:
            return ValuesField(spec.name, value, known, people=spec.type == "person_list")
        return TextField(spec.name, value, date_format_hint(spec.precision) if spec.type == "date" else "", known)

    def compose(self):
        with Horizontal(id="head"):
            action = "New entry" if self._original is None else "Edit"
            yield Label(f"{action}: {self.context.schema.name}", id="title", markup=False)
            yield Label("", id="key", markup=False)
        with Body(id="body"):
            for spec in self._fields:
                if not spec.collapsed:
                    yield FieldRow(spec.name, self._control(spec))
            collapsed = [spec for spec in self._fields if spec.collapsed]
            if collapsed:
                holds_value = any(self._start[spec.name] not in ("", self._default(spec)) for spec in collapsed)
                with Collapsible(title=self._more_title(collapsed), collapsed=not holds_value):
                    for spec in collapsed:
                        yield FieldRow(spec.name, self._control(spec))
        yield Static("", id="status", markup=False)
        yield Footer(show_command_palette=False)

    def _more_title(self, collapsed: list[FieldSpec]) -> str:
        labels = [self.context.schema.label(spec.name).removesuffix(" (en)").removesuffix(" (fr)") for spec in collapsed]
        return "More fields: " + ", ".join(dict.fromkeys(label if label.isupper() else label.lower() for label in labels))

    def on_mount(self) -> None:
        self._order_languages()
        if self._original is not None:
            # What was already wrong is worth knowing before starting.
            self._flagged.update(self._check().warnings)
        self._refresh()
        self._focus_first()

    def _focus_first(self) -> None:
        self.go_to(self._fields[0].name)

    # --- Reading the form ----------------------------------------------------

    def row(self, name: str) -> FieldRow:
        return self.query_one(f"#row-{name}", FieldRow)

    def control(self, name: str):
        return self.row(name).control

    def note(self, name: str) -> str:
        return self.row(name).note

    def is_shown(self, name: str) -> bool:
        row = self.row(name)
        return row.display and not any(isinstance(box, Collapsible) and box.collapsed for box in row.ancestors)

    @property
    def current(self) -> str | None:
        """The field holding the cursor."""
        return self._field_of(self.focused)

    def _field_of(self, widget) -> str | None:
        while widget is not None:
            if isinstance(widget, FieldRow):
                return widget.field_name
            widget = widget.parent
        return None

    def values(self) -> dict[str, str]:
        """What would be stored: a field that doesn't apply is blank."""
        typed = {spec.name: control_value(self.control(spec.name)) for spec in self._fields}
        typed = {name: value if value == self._start[name] else value.strip() for name, value in typed.items()}
        values = {
            spec.name: "" if spec.is_skipped(typed) else typed[spec.name] for spec in self._fields
        }
        return {spec.name: values[spec.name] for spec in self.context.schema.fields if spec.name in values}

    def _check(self):
        c = self.context
        return check_draft(c.schema, c.vocab, c.handler, self.values(), self._original)

    # --- Moving --------------------------------------------------------------

    def _stops(self) -> list:
        """Where the cursor can go, from top to bottom. Textual's own order
        lags behind when fields have just moved or disappeared."""
        stops = []
        for child in self.query_one("#body").children:
            rows = [child]
            if isinstance(child, Collapsible):
                stops.append(child.query_one(CollapsibleTitle))
                rows = [] if child.collapsed else list(child.query(FieldRow))
            stops += [row.control.focus_target for row in rows if row.display]
        return stops

    def action_move(self, step: int) -> None:
        if not self._settled(lambda: self.action_move(step)):
            return
        stops = self._stops()
        current = self.current
        here = next(
            (i for i, stop in enumerate(stops) if stop is self.focused or current and self._field_of(stop) == current),
            -1 if step > 0 else 0,
        )
        self.screen.set_focus(stops[(here + step) % len(stops)])

    def _settled(self, after: Callable[[], None]) -> bool:
        """False if the field holds a name that must be asked about before
        leaving it; `after` runs once it is."""
        control = self.control(self.current) if self.current else None
        return not isinstance(control, ValuesField) or not control.pending or control.settle(after)

    def action_page(self, step: int) -> None:
        body = self.query_one("#body")
        body.scroll_page_down() if step > 0 else body.scroll_page_up()

    @on(Done)
    def _go_on(self) -> None:
        self.action_move(1)

    def show_more(self, shown: bool = True) -> None:
        for box in self.query(Collapsible):
            box.collapsed = not shown

    def go_to(self, name: str) -> None:
        if not self.is_shown(name):
            self.show_more()
        self.screen.set_focus(self.control(name).focus_target)

    # --- Following what is typed ---------------------------------------------

    @on(Edited)
    def _on_edited(self, event: Edited) -> None:
        name = event.field_name
        value = control_value(self.control(name))
        if value != self._last[name]:
            self._last[name] = value
            spec = self.context.schema.get_field(name)
            if spec.language_of:
                self._order_languages()
            if spec.fill_from and value != self._filled.get(name):
                self._by_hand.add(name)
            self._fill_from(name)
        self._refresh()

    def _fill_from(self, source: str) -> None:
        """Fills the fields that follow `source`, unless they hold a value
        of their own."""
        schema = self.context.schema
        for spec in self._fields:
            if spec.name in self._by_hand or not spec.fill_from or source not in schema.source_fields(spec.fill_from):
                continue
            control = self.control(spec.name)
            current = control_value(control)
            if current and current != self._filled.get(spec.name):
                continue
            entry = {**self.values(), "id": (self._original or {}).get("id")}
            value = filled_value(schema, self.context.rows, spec.name, entry) or ""
            if value != current:
                self._filled[spec.name] = value
                control.store(value)

    def on_descendant_blur(self, event) -> None:
        name = self._field_of(event.widget)
        if name is None:
            return
        control, target = self.control(name), self.focused
        if control_value(control) != self._start[name]:
            self._flagged.add(name)
        # A click elsewhere: the keys that leave a field ask beforehand.
        elsewhere = target is not None and self._field_of(target) != name and not self._busy()
        if elsewhere and isinstance(control, ValuesField) and control.pending:
            if not control.settle(lambda: self.screen.set_focus(target)) and not control.problem:
                self.screen.set_focus(control.focus_target)
        self._refresh()

    def suggestions(self) -> list[str]:
        """The values offered right now."""
        return next((list(box.items) for box in self.query(SuggestionList) if box.is_open), [])

    def _similar_note(self, name: str) -> str:
        """Points out known values a new one may be a misspelling of."""
        schema, control = self.context.schema, self.control(name)
        if not self._known.suggests(schema, name):
            return ""
        if isinstance(control, ValuesField):
            values = control.items
        elif name in self._flagged and name != self.current:
            values = [control_value(control)]
        else:
            return ""
        found = []
        for value in values:
            if (name, value) not in self._similar:
                self._similar[name, value] = "; ".join(similar(value, self._known.values(schema, name)))
            found.append(self._similar[name, value])
        found = [text for text in found if text]
        return f"New name. Similar: {'; '.join(found)}" if found else ""

    def _order_languages(self) -> None:
        """The chosen language goes first in every pair, the schema's
        order when none is chosen."""
        spec = self.context.schema.language_field()
        chosen = control_value(self.control(spec.name)) if spec else ""
        names = [field.name for field in self._fields]
        for base in self.context.schema.bilingual_bases():
            pair = sorted((n for n in (f"{base}_en", f"{base}_fr") if n in names), key=names.index)
            if len(pair) < 2:
                continue
            first, second = sorted(pair, key=lambda name: not name.endswith(f"_{chosen}")) if chosen else pair
            row, other = self.row(first), self.row(second)
            if row.parent is other.parent:
                row.parent.move_child(row, before=other)

    def _refresh(self) -> None:
        """Hides what doesn't apply, and updates labels and notes."""
        values = self.values()
        check = self._check()
        for spec in self._fields:
            row = self.row(spec.name)
            row.display = not spec.is_skipped(values)
            row.set_label(self.context.schema.label(spec.name) + (" *" if spec.is_required(values) else ""))
            error = getattr(row.control, "problem", "")
            note = ""
            if spec.name in self._flagged:
                error = error or check.invalid.get(spec.name) or check.missing.get(spec.name) or ""
                note = check.warnings.get(spec.name) or ""
            row.set_note(error or note or self._similar_note(spec.name), error=bool(error))
        self._set_status(check.warnings.get("") or "")

    def _set_status(self, text: str, error: bool = False) -> None:
        status = self.query_one("#status", Static)
        status.update(text)
        status.display = bool(text)
        status.set_class(error, "error")

    # --- Saving and leaving --------------------------------------------------

    def _busy(self) -> bool:
        """True while a question is on screen."""
        return isinstance(self.screen, ModalScreen)

    def action_save(self) -> None:
        if not self._busy():
            self._save_entry()

    @work(exclusive=True)
    async def _save_entry(self) -> None:
        for control in self.query(ValuesField):
            if control.pending:
                self.go_to(control.field_name)
                if not control.settle(self.action_save):
                    return
        check = self._check()
        self._flagged.update(spec.name for spec in self._fields)
        self._refresh()
        if check.invalid:
            self._go_to_first(check.invalid)
            return
        if check.missing:
            names = ", ".join(self.context.schema.label(name) for name in self._in_order(check.missing))
            text = f"Missing: {names}.\nThe entry can be saved as is: `parco lint` will list what is missing."
            if await self.push_screen_wait(Ask(text, [("back", "Go back"), ("save", "Save incomplete")])) == "back":
                self._go_to_first(check.missing)
                return
        result = FormResult(None, self.values())
        problem = self._save(result) if self._save else None
        if problem:
            self._set_status(problem, error=True)
        else:
            self.exit(result)

    def _in_order(self, names) -> list[str]:
        """Fields from top to bottom, as shown."""
        return [row.field_name for row in self.query(FieldRow) if row.field_name in names]

    def _go_to_first(self, names) -> None:
        self.go_to(self._in_order(names)[0])

    def _changed(self) -> bool:
        pending = any(control.pending for control in self.query(ValuesField))
        return pending or any(control_value(self.control(name)) != value for name, value in self._start.items())

    @work(exclusive=True)
    async def action_cancel(self) -> None:
        if self._busy():
            return
        if self._changed():
            answer = await self.push_screen_wait(Ask("Leave without saving?", [("stay", "Keep editing"), ("leave", "Leave")]))
            if answer == "stay":
                return
        self.exit(None)
