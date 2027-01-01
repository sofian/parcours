"""The full-screen form `parco add` and `parco edit` open (see SPECS.md,
"Data entry"). Imported only by those two, so that Textual never slows
the other commands down. The rules are the core's: this shows them."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from textual import on, work
from textual.app import App
from textual.binding import Binding
from textual.containers import Horizontal, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Collapsible, Footer, Label, Static
from textual.widgets._collapsible import CollapsibleTitle

from ..core.additions import (
    Addition, NewName, addition_problem, asked_fields, first_values, new_name, used_additions,
)
from ..core.data import load_category_rows
from ..core.dates import date_format_hint
from ..core.draft import check_draft, duplicates
from ..core.entries import InvalidKey, NameRefused
from ..core.glossaries import Glossaries, load_glossaries
from ..core.handlers.base import CategoryHandler
from ..core.keys import GIVEN, KeySettings, key_after_edit, key_problem, propose_key
from ..core.schema import CategorySchema, FieldSpec
from ..core.suggest import KnownValues, filled_value, similar
from .form_widgets import (
    YES_NO, Ask, Choice, Done, Edited, FieldRow, LongText, NamePanel, TextField, ValuesField, control_value,
)
from .wizard import row_label

_KEY_HELP = "The entry's short name in the data repo. It follows what you type until you write your own."
_GIVEN_KEY_HELP = "The entry's short name in the data repo, which you choose."


@dataclass
class FormContext:
    data_dir: Path
    schema: CategorySchema
    schemas: dict[str, CategorySchema]
    vocab: dict[str, list[str]]
    handler: CategoryHandler
    settings: KeySettings
    rows: list[dict]
    glossaries: Glossaries


@dataclass
class FormResult:
    key: str | None  # None for a category without `key:`
    values: dict[str, str]
    additions: list[Addition] = field(default_factory=list)   # the new names it brings


class Body(VerticalScroll, can_focus=False, inherit_bindings=False):
    """The fields. The arrows are left to the form."""


class EntryForm(App[FormResult | None]):
    """`original` is the entry being edited, None for a new one. `save`
    writes the result; it returns a message if it couldn't, or raises
    `InvalidKey` if the key was taken in the meantime."""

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
    #help { height: auto; padding: 0 1; background: $primary 20%; display: none; }
    #status { height: auto; max-height: 3; padding: 0 1; background: $panel; color: $warning; }
    #status.error { color: $error; }
    Ask, NamePanel { align: center middle; }
    #ask, #names { width: 64; max-width: 100%; height: auto; padding: 1 2; background: $panel; border: round $primary; }
    #ask Label { width: 1fr; height: auto; }
    #ask Horizontal { height: auto; margin-top: 1; }
    #names > Label { width: 1fr; height: auto; margin-bottom: 1; }
    #names > Horizontal { height: auto; }
    #names > #problem { color: $error; display: none; }
    #ask Button, #names Button { margin-right: 2; }
    """
    BINDINGS = [
        Binding("down", "move(1)", "Fields", key_display="↑↓"),
        Binding("up", "move(-1)", show=False),
        Binding("tab", "move(1)", show=False),
        Binding("shift+tab", "move(-1)", show=False),
        Binding("pageup", "page(-1)", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("f2", "help", "Help"),
        Binding("f3", "names", "Names"),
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
        self._start_key(prefill.get("id") or "")
        self._last = dict(self._start)      # values already dealt with
        self._flagged: set[str] = set()     # fields left at least once: their problems show
        self._filled: dict[str, str] = {}   # what `fill_from` put in a field
        self._by_hand: set[str] = set()     # `fill_from` fields the user took over
        self._known = KnownValues(context.data_dir, context.schemas)
        self._similar: dict[tuple[str, str], str] = {}
        self._additions: dict[NewName, Addition] = {}   # what was said about new names
        self._skipped: set[NewName] = set()             # those not to ask about again
        self._asking = False
        self._matches = []                  # entries this one may repeat
        self._confirmed: set[str | None] = set()   # those the user said are different
        self._timer = None
        self._save_problem = ""
        self._help = False
        self._entry_warning = ""
        # Kept rather than looked up: a question over the form, or the form
        # closing, would hide them from Textual's queries.
        self._rows: dict[str, FieldRow] = {}
        self._head = Label("", id="key", markup=False)
        self._panel = Static("", id="help", markup=False)
        self._status = Static("", id="status", markup=False)
        self._body = Body(id="body")
        self._more: Collapsible | None = None

    # --- The key --------------------------------------------------------------

    def _start_key(self, key: str) -> None:
        self._own_id = None if self._original is None else self._original.get("id") or ""
        self._find_taken()
        self._shown_key = self._first_key = key
        # A key someone typed; any other one follows the values.
        self._key_typed = self._given or bool(key) and key != self._own_id

    def _find_taken(self) -> None:
        ids = [row.get("id") for row in self.context.rows]
        self._taken = [key for key in ids if self._own_id is None or (key or "") != self._own_id]

    @property
    def _given(self) -> bool:
        return self.context.schema.key == GIVEN

    def _follow_key(self) -> str:
        """The key as it stands. A new entry's is remade from its values
        until someone types one."""
        if self._key_typed:
            return self.control("id").value.strip()
        if self._own_id:
            return self._own_id
        c = self.context
        key = propose_key(c.schema, c.settings, self.values(), self._taken)
        # Only the category's name is left when there is nothing to make it from.
        self._shown_key = "" if key == c.schema.name else key
        return key

    def _new_key(self) -> str:
        """The key an edited entry would now get."""
        if self._key_typed or not self._own_id:
            return self._follow_key()
        c = self.context
        return key_after_edit(c.schema, c.settings, self._original, self.values(), self._taken)

    def _refresh_key(self) -> None:
        key, control = self._follow_key(), self.control("id")
        if not self._key_typed and control.value != self._shown_key:
            control.store(self._shown_key)
        new = self._new_key()
        shown = control.value.strip() if new == key else f"{key} → {new}"
        self._head.update(shown)
        problem = key_problem(key, self._taken) if "id" in self._flagged and self._key_typed else None
        row = self.row("id")
        row.set_label("Key *" if self._given else "Key")
        warning = self._check().warnings.get("id") or "" if "id" in self._flagged else ""
        row.set_note(problem or warning, error=bool(problem))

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
            yield self._head
        key = [self._new_row("id", TextField("id", self._shown_key))] if self.context.schema.key is not None else []
        with self._body:
            if self._given:
                yield from key
            for spec in self._fields:
                if not spec.collapsed:
                    yield self._new_row(spec.name, self._control(spec))
            collapsed = [spec for spec in self._fields if spec.collapsed]
            if collapsed or key and not self._given:
                holds_value = any(self._start[spec.name] not in ("", self._default(spec)) for spec in collapsed)
                self._more = Collapsible(title=self._more_title(collapsed), collapsed=not holds_value)
                with self._more:
                    for spec in collapsed:
                        yield self._new_row(spec.name, self._control(spec))
                    if not self._given:
                        yield from key
        yield self._panel
        yield self._status
        yield Footer(show_command_palette=False)

    def _new_row(self, name: str, control) -> FieldRow:
        self._rows[name] = FieldRow(name, control)
        return self._rows[name]

    def _more_title(self, collapsed: list[FieldSpec]) -> str:
        labels = [self.context.schema.label(spec.name).removesuffix(" (en)").removesuffix(" (fr)") for spec in collapsed]
        if self.context.schema.key is not None and not self._given:
            labels.append("key")
        return "More fields: " + ", ".join(dict.fromkeys(label if label.isupper() else label.lower() for label in labels))

    def on_mount(self) -> None:
        self._order_languages()
        if self._original is not None:
            # What was already wrong is worth knowing before starting.
            self._flagged.update(self._check().warnings)
        self._refresh()
        self._find_matches()
        self._focus_first()

    def _focus_first(self) -> None:
        visible = [spec.name for spec in self._fields if not spec.collapsed and self.is_shown(spec.name)]
        self.go_to("id" if self._given else next(iter(visible), self._fields[0].name))

    # --- Reading the form ----------------------------------------------------

    def _lists(self) -> list[ValuesField]:
        return [row.control for row in self._rows.values() if isinstance(row.control, ValuesField)]

    def row(self, name: str) -> FieldRow:
        return self._rows[name]

    def control(self, name: str):
        return self.row(name).control

    def note(self, name: str) -> str:
        return self.row(name).note

    def is_shown(self, name: str) -> bool:
        row = self.row(name)
        return row.display and not (self._more is not None and self._more.collapsed and self._more in row.ancestors)

    @property
    def focused(self):
        """Nothing once the form is closed: events can still come in then."""
        return super().focused if self.screen_stack else None

    @property
    def current(self) -> str | None:
        """The field holding the cursor."""
        return self._field_of(self.focused)

    def _field_of(self, widget) -> str | None:
        while widget is not None:
            if isinstance(widget, FieldRow) and self._rows.get(widget.field_name) is widget:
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
        key = {"id": self.control("id").value.strip()} if c.schema.key is not None else {}
        return check_draft(c.schema, c.vocab, c.handler, {**key, **self.values()}, self._original)

    # --- Moving --------------------------------------------------------------

    def _stops(self) -> list:
        """Where the cursor can go, from top to bottom. Textual's own order
        lags behind when fields have just moved or disappeared."""
        stops = []
        for child in self._body.children:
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
        name = self.current
        if name is None or name == "id":
            return True
        control = self.control(name)
        if isinstance(control, ValuesField):
            return not control.pending or control.settle(after)
        if self._needs_translation(name):
            self._ask_names(name, after)
            return False
        return True

    # --- New names and words --------------------------------------------------

    def _new_name(self, name: str) -> NewName | None:
        """What `F3` could say about a field's value."""
        if name == "id":
            return None
        return new_name(self.context.glossaries, self.context.schema, name, control_value(self.control(name)))

    def _was_there(self, name: str) -> bool:
        """Whether the edited entry already had this value."""
        return self._original is not None and control_value(self.control(name)) == (self._original.get(name) or "")

    def _needs_translation(self, name: str) -> bool:
        """Whether a field holds a new word still to ask about."""
        new = self._new_name(name)
        return (
            new is not None and new.category is None and not self._was_there(name)
            and new not in self._additions and new not in self._skipped
        )

    def _names_note(self, name: str) -> str:
        new = self._new_name(name)
        if new is None:
            return ""
        added = new in self._additions
        if new.category is None:
            return "With its translation. F3 changes it" if added else "No translation. F3 adds it" if new in self._skipped else ""
        if added:
            return f"New {new.glossary}, with its names. F3 changes them"
        used = {value.casefold() for value in self._known.values(self.context.schema, name)}
        return "" if new.value.casefold() in used or self._was_there(name) else f"New {new.glossary}. F3 adds its names"

    def action_names(self) -> None:
        name = self.current
        if name is not None and not self._busy() and self._new_name(name) is not None:
            self._ask_names(name)

    def _ask_names(self, name: str, after: Callable[[], None] = lambda: None) -> None:
        if not self._asking:   # a second key press before the panel is there
            self._asking = True
            self._open_panel(name, after)

    @work
    async def _open_panel(self, name: str, after: Callable[[], None]) -> None:
        try:
            await self._ask_about(name)
        finally:
            self._asking = False
        after()

    async def _ask_about(self, name: str) -> None:
        """Opens the panel about a field's new name, as it was last left."""
        c, new = self.context, self._new_name(name)
        if new is None:
            return
        values = self._additions[new].values if new in self._additions else first_values(new, c.schemas)
        controls = [
            (label, Choice(spec.name, [(v, v) for v in map(str, c.vocab.get(spec.vocab, []))], values[spec.name])
             if spec.vocab else TextField(spec.name, values[spec.name]))
            for label, spec in asked_fields(new, c.schemas)
        ]
        panel = NamePanel(f"New {new.glossary}: {new.value}", controls, lambda values: addition_problem(new, values))
        answer = await self.push_screen_wait(panel)
        if answer is not None:
            self._additions[new] = Addition(new, answer)
        else:
            self._skipped.add(new)
        self._refresh()

    def action_page(self, step: int) -> None:
        self._body.scroll_page_down() if step > 0 else self._body.scroll_page_up()

    @on(Done)
    def _go_on(self) -> None:
        if self.screen_stack:   # empty once the form is closed
            self.action_move(1)

    def show_more(self, shown: bool = True) -> None:
        if self._more is not None:
            self._more.collapsed = not shown

    def go_to(self, name: str) -> None:
        if not self.is_shown(name):
            self.show_more()
        self.screen.set_focus(self.control(name).focus_target)

    # --- Following what is typed ---------------------------------------------

    @on(Edited)
    def _on_edited(self, event: Edited) -> None:
        name = event.field_name
        if name == "id":
            if self.control("id").value != self._shown_key:   # not the form's own update
                self._key_typed = True
                self._save_problem = ""
            self._refresh()
            return
        value = control_value(self.control(name))
        if value != self._last[name]:
            self._last[name] = value
            self._save_problem = ""
            spec = self.context.schema.get_field(name)
            if spec.language_of:
                self._order_languages()
            if spec.fill_from and value != self._filled.get(name):
                self._by_hand.add(name)
            self._fill_from(name)
            if self._timer is not None:
                self._timer.stop()
            self._timer = self.set_timer(0.15, self._find_matches)   # once the typing pauses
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
        if name == "id":
            self._leave_key()
            self._refresh()
            return
        control, target = self.control(name), self.focused
        if control_value(control) != self._start[name]:
            self._flagged.add(name)
        # A click elsewhere: the keys that leave a field ask beforehand.
        elsewhere = target is not None and self._field_of(target) != name and not self._busy()
        if elsewhere and isinstance(control, ValuesField) and control.pending:
            if not control.settle(lambda: self.screen.set_focus(target)) and not control.problem:
                self.screen.set_focus(control.focus_target)
        elif elsewhere and self._needs_translation(name):
            self._ask_names(name)
        self._refresh()

    def _leave_key(self) -> None:
        """A key left blank goes back to following the values."""
        if self.control("id").value.strip():
            self._flagged.add("id")
        elif not self._given:
            self._key_typed = False
            self._shown_key = self._own_id or ""
            self.control("id").store(self._shown_key)

    def _find_matches(self) -> None:
        entry = {"id": self._follow_key() if self.context.schema.key is not None else self._own_id or "", **self.values()}
        self._matches = duplicates(self.context.handler, entry, self.context.rows, self._own_id)
        self._show_status()

    def _named(self, kind: str) -> list[str]:
        """The matches of one kind, as "key (title · event)"."""
        by_id = {row.get("id"): row for row in self.context.rows}
        ids = dict.fromkeys(match.existing_row_id for match in self._matches if match.kind == kind)
        language = self.context.settings.language
        return [f"{row_id} ({row_label(self.context.schema, by_id[row_id], language)})" for row_id in ids]

    def on_descendant_focus(self) -> None:
        self._show_help()

    def action_help(self) -> None:
        self._help = not self._help
        self._show_help()

    def _show_help(self) -> None:
        name = self.current
        self._panel.display = self._help
        if self._help and name:
            self._panel.update(self._help_text(name))

    def _help_text(self, name: str) -> str:
        schema = self.context.schema
        spec = schema.get_field(name)
        group = next((group for group in schema.require_one_of if name in group), None)
        if name == "id":
            need = "required" if self._given else "optional"
        elif spec.is_required(self.values()):
            need = "required"
        else:
            need = f"at least one of {', '.join(map(schema.label, group))}" if group else "optional"
        lines = [f"{schema.label(name)}: {need}"]
        if name == "id":
            lines.append(spec.help or (_GIVEN_KEY_HELP if self._given else _KEY_HELP))
        elif spec.help:
            lines.append(spec.help)
        if spec.type == "date":
            lines.append(f"Written {date_format_hint(spec.precision)}.")
        if isinstance(self.control(name), ValuesField):
            lines.append("Enter adds what is typed; Backspace on an empty line removes the last one.")
        return "\n".join(lines)

    def suggestions(self) -> list[str]:
        """The values offered right now."""
        controls = [row.control for row in self._rows.values()]
        lines = [getattr(control, "entry", control) for control in controls]
        return next((list(line.list.items) for line in lines if isinstance(line, TextField) and line.list.is_open), [])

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

    def _value_note(self, name: str) -> str:
        similar_to, names = self._similar_note(name), self._names_note(name)
        if similar_to and names:
            return f"{similar_to}. {names.replace('. ', '? ', 1)}"   # a mistake, or really new?
        return similar_to or names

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
            row.set_note(error or note or self._value_note(spec.name), error=bool(error))
        if self.context.schema.key is not None:
            self._refresh_key()
        self._entry_warning = check.warnings.get("") or ""
        self._show_status()

    def _show_status(self) -> None:
        lines = [self._save_problem, self._entry_warning]
        for kind, text in (("duplicate", "Looks like"), ("related", "Related")):
            named = self._named(kind)
            lines.append(f"{text}: {'; '.join(named[:3])}" if named else "")
        text = "\n".join(line for line in lines if line)
        self._status.update(text)
        self._status.display = bool(text)
        self._status.set_class(bool(self._save_problem), "error")

    # --- Saving and leaving --------------------------------------------------

    def _busy(self) -> bool:
        """True while a question is on screen."""
        return isinstance(self.screen, ModalScreen)

    def action_save(self) -> None:
        if isinstance(self.screen, NamePanel):
            self.screen.accept()
        elif not self._busy():
            self._save_entry()

    @work(exclusive=True)
    async def _save_entry(self) -> None:
        for control in self._lists():
            if control.pending:
                self.go_to(control.field_name)
                if not control.settle(self.action_save):
                    return
        has_key = self.context.schema.key is not None
        if has_key:
            self._leave_key()
        check = self._check()
        self._flagged.update(self._start, ["id"])
        self._refresh()
        self._find_matches()
        if has_key and key_problem(self._follow_key(), self._taken):
            self.go_to("id")
            return
        if check.invalid:
            self._go_to_first(check.invalid)
            return
        if check.missing:
            names = ", ".join(self.context.schema.label(name) for name in self._in_order(check.missing))
            text = f"Missing: {names}.\nThe entry can be saved as is: `parco lint` will list what is missing."
            if await self.push_screen_wait(Ask(text, [("back", "Go back"), ("save", "Save incomplete")])) == "back":
                self._go_to_first(check.missing)
                return
        for spec in self._fields:
            if self.row(spec.name).display and self._needs_translation(spec.name):
                await self._ask_about(spec.name)
        if not await self._not_a_duplicate():
            return
        key, values = await self._final_key() if has_key else None, self.values()
        result = FormResult(key, values, used_additions(self.context.schema, values, self._additions.values()))
        try:
            self._save_problem = (self._save(result) if self._save else None) or ""
        except NameRefused as exc:
            self._save_problem = f"{exc} Save again to use it as it is."
            self._read_names_again()
        except InvalidKey as exc:
            # Taken by another program since the form opened: look again at
            # what is there, which may also be the same entry.
            self._save_problem = str(exc)
            self.context.rows = load_category_rows(self.context.data_dir, self.context.schema.name)
            self._find_taken()
            self._find_matches()
            if self._key_typed:
                self.go_to("id")
        if self._save_problem:
            self._refresh()
        else:
            self.exit(result)

    def _read_names_again(self) -> None:
        """Drops what was said about names that got a row since."""
        c = self.context
        c.glossaries = load_glossaries(c.data_dir, c.schemas, required=False)
        self._additions = {
            name: added for name, added in self._additions.items() if not c.glossaries.is_known(name.glossary, name.value)
        }

    async def _not_a_duplicate(self) -> bool:
        """Asks once about entries this one seems to repeat."""
        found = {match.existing_row_id for match in self._matches if match.kind == "duplicate"} - self._confirmed
        if not found:
            return True
        text = "This looks like an entry you already have:\n" + "\n".join(self._named("duplicate")[:5])
        if await self.push_screen_wait(Ask(text, [("back", "Go back"), ("save", "Save anyway")])) == "back":
            return False
        self._confirmed |= found
        return True

    async def _final_key(self) -> str:
        key, new = self._follow_key(), self._new_key()
        if new == key:
            return key
        answers = [("new", "Use the new key"), ("keep", "Keep the current one")]
        answer = await self.push_screen_wait(Ask(f"Key: {key} → {new}", answers, back="keep"))
        return new if answer == "new" else key

    def _in_order(self, names) -> list[str]:
        """Fields from top to bottom, as shown."""
        rows = [row for child in self._body.children for row in ([child] if isinstance(child, FieldRow) else child.query(FieldRow))]
        return [row.field_name for row in rows if row.field_name in names]

    def _go_to_first(self, names) -> None:
        self.go_to(self._in_order(names)[0])

    def _changed(self) -> bool:
        pending = any(control.pending for control in self._lists())
        key_changed = self.context.schema.key is not None and self._key_typed and self.control("id").value != self._first_key
        return pending or key_changed or bool(self._additions) or any(control_value(self.control(name)) != value for name, value in self._start.items())

    def action_cancel(self) -> None:
        # Checked before the worker starts: an exclusive one stops the
        # worker that waits for the question on screen.
        if not self._busy():
            self._cancel()

    @work(exclusive=True)
    async def _cancel(self) -> None:
        if self._changed():
            answer = await self.push_screen_wait(Ask("Leave without saving?", [("stay", "Keep editing"), ("leave", "Leave")]))
            if answer == "stay":
                return
        self.exit(None)
