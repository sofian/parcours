"""The entry form's widgets: one control per kind of field, the line that
holds it, and the question box (see `form.py`). Every control has a
`field_name` and a `value`, and tells the form what happens to it with
the two messages below."""

from collections.abc import Callable

from rich.text import Text
from textual import events, on
from textual.actions import SkipAction
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, OptionList, Select, Static, TextArea
from textual.widgets._select import SelectOverlay

from ..core.names import InvalidPersonListError, name_options, parse_person_list
from ..core.suggest import matching, split_values

YES_NO = [("yes", "true"), ("no", "false")]


class Edited(Message):
    """A control's value changed, typed or not."""

    def __init__(self, name: str):
        super().__init__()
        self.field_name = name


class Done(Message):
    """The user is finished with a control: go to the next one."""


class SuggestionList(OptionList, can_focus=False):
    """The values offered under a line of text, which keeps the cursor.
    Nothing is highlighted until an arrow key goes into the list, except
    when it asks a question (`ask`)."""

    def __init__(self, field: "TextField"):
        super().__init__(markup=False)
        self._field = field
        self.items: list[str] = []
        self.asking = False

    @property
    def is_open(self) -> bool:
        return bool(self.items)

    @property
    def chosen(self) -> str | None:
        return self.items[self.highlighted] if self.is_open and self.highlighted is not None else None

    def _show(self, items: list[str], labels: list[Text], asking: bool) -> None:
        self.items, self.asking = items, asking
        self.clear_options()
        self.add_options(labels)
        self.highlighted = 0 if asking else None
        self.display = bool(items)

    def suggest(self, values: list[str]) -> None:
        self._show(values, [Text(value) for value in values], asking=False)

    def ask(self, options: list[tuple[str, str]]) -> None:
        width = max(len(value) for value, _ in options)
        labels = [Text.assemble(value.ljust(width), (f"   {hint}", "italic")) for value, hint in options]
        self._show([value for value, _ in options], labels, asking=True)

    def close(self) -> None:
        if self.is_open:
            self._show([], [], asking=False)

    def step(self, step: int) -> None:
        """Moves in the list; up from its first line goes back to the text."""
        if self.highlighted is None:
            self.highlighted = 0 if step > 0 else None
        elif self.highlighted + step < 0:
            self.highlighted = 0 if self.asking else None
        else:
            self.highlighted = min(self.highlighted + step, len(self.items) - 1)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:   # a click
        event.stop()
        self._field.take(self.items[event.option_index])


class TextField(Input):
    """One line of text. `Enter` keeps it as typed and goes on. With
    `known` values, the ones it matches are suggested under it."""

    BINDINGS = [
        Binding("enter", "submit", show=False),
        Binding("down", "arrow(1)", show=False),
        Binding("up", "arrow(-1)", show=False),
        Binding("escape", "close_list", show=False),
    ]

    def __init__(self, name: str, value: str = "", hint: str = "", known: list[str] | None = None, id: str | None = None):
        super().__init__(value=value, placeholder=hint, id=id or f"field-{name}", select_on_focus=False)
        self.field_name = name
        self.known = known or []
        self.list = SuggestionList(self)

    @property
    def focus_target(self):
        return self

    def store(self, text: str) -> None:
        self.value = text
        self.cursor_position = len(text)

    @on(Input.Changed)
    def _edited(self, event: Input.Changed) -> None:
        event.stop()
        self._suggest()
        self.post_message(Edited(self.field_name))

    def _suggest(self) -> None:
        text = self.value.strip()
        offered = [] if not self.has_focus or text in self.known else matching(text, self.known)
        if offered or self.list.is_open:
            self.list.suggest(offered)

    def on_blur(self) -> None:
        self.list.close()

    async def action_submit(self) -> None:
        if self.list.chosen is not None:
            self.take(self.list.chosen)
        else:
            self.list.close()
            self.keep()

    def action_arrow(self, step: int) -> None:
        if self.list.is_open and (step > 0 or self.list.highlighted is not None):
            self.list.step(step)
        else:
            raise SkipAction   # the form's: another field

    def action_close_list(self) -> None:
        if not self.list.is_open:
            raise SkipAction   # the form's: cancel
        self.list.close()

    def take(self, value: str) -> None:
        """A suggestion was chosen."""
        self.value = value
        self.cursor_position = len(value)
        self.list.close()
        self.post_message(Edited(self.field_name))   # first: it can fill the next field
        self.post_message(Done())

    def keep(self) -> None:
        """`Enter` on the text itself."""
        self.post_message(Done())


class Item(Static):
    """One value of a list; a click removes it."""

    def __init__(self, value: str):
        super().__init__(f"{value} ✕", markup=False, classes="item")
        self._value = value

    def on_click(self) -> None:
        next(node for node in self.ancestors if isinstance(node, ValuesField)).remove_item(self._value)


class ItemInput(TextField):
    """The line where the next value of a list is typed."""

    def __init__(self, owner: "ValuesField", hint: str, known: list[str]):
        super().__init__(owner.field_name, hint=hint, known=known, id=f"input-{owner.field_name}")
        self._owner = owner

    @on(Input.Changed)
    def _typed(self) -> None:
        self._owner.typed()

    def take(self, value: str) -> None:
        self._owner.answer(value)

    def keep(self) -> None:
        if not self._owner.pending:
            self.post_message(Done())
        else:
            self._owner.settle()

    def action_delete_left(self) -> None:
        if self.value:
            super().action_delete_left()
        else:
            self._owner.remove_last()


class ValuesField(Vertical):
    """Values added one by one, stored joined by `; `. A new name that can
    be read several ways opens a question instead of being guessed at."""

    def __init__(self, name: str, value: str, known: list[str], people: bool):
        super().__init__(id=f"field-{name}")
        self.field_name = name
        self._people = people
        self._stored = value               # kept as it is while its items don't change
        self.items = split_values(value)
        self._known = set(known)
        self._known_as = {_displayed(person): person for person in reversed(known)} if people else {}
        self.entry = ItemInput(self, "a name, Enter to add" if people else "a title, Enter to add", known)
        self._after = None                 # what to do once the open question is answered
        self.problem = ""

    def compose(self):
        with Vertical(classes="items"):
            yield from map(Item, self.items)
        yield self.entry
        yield self.entry.list

    @property
    def focus_target(self):
        return self.entry

    @property
    def value(self) -> str:
        return self._stored if self.items == split_values(self._stored) else "; ".join(self.items)

    @property
    def pending(self) -> str:
        """Typed but not added yet."""
        return self.entry.value.strip()

    def store(self, text: str) -> None:
        self._stored, self.items = text, split_values(text)
        self._show_items()

    def _readings(self, text: str) -> tuple[list[str], list[tuple[str, str]]]:
        """The values to add for a typed text, or the options to ask about."""
        pieces = split_values(text)
        if not self._people:
            return pieces, []
        added = []
        for piece in pieces:
            known = piece if piece in self._known else self._known_as.get(piece)
            options = [] if known else name_options(piece)
            if len(options) > 1 and len(pieces) > 1:
                raise InvalidPersonListError("Add these names one at a time, or write each one 'Last, First'.")
            if len(options) > 1:
                return [], [
                    (option.value, f"family name: {option.family}" if option.family else "keep exactly as written")
                    for option in options
                ]
            added.append(known or options[0].value)
        return added, []

    def settle(self, after=None) -> bool:
        """Adds what is typed. False if it can't yet: a question is open,
        whose answer adds it and then calls `after`, or it is unreadable."""
        try:
            values, options = self._readings(self.pending)
        except InvalidPersonListError as exc:
            self.problem = str(exc)
            self.post_message(Edited(self.field_name))
            return False
        if options:
            self.entry.list.ask(options)
            self._after = after
            return False
        self._add(values)
        return True

    def answer(self, value: str) -> None:
        """A suggestion or a reading was chosen."""
        after, self._after = self._after, None
        self._add([value])
        if after is not None:
            after()

    def typed(self) -> None:
        self._after = None
        self.problem = ""

    def _add(self, values: list[str]) -> None:
        self.entry.list.close()
        if self.entry.value:
            self.entry.value = ""
        if values:
            self.items = list(dict.fromkeys(self.items + values))
            self._show_items()

    def remove_item(self, value: str) -> None:
        self.items = [item for item in self.items if item != value]
        self._show_items()

    def remove_last(self) -> None:
        if self.items:
            self.remove_item(self.items[-1])

    def _show_items(self) -> None:
        box = self.query_one(".items")
        box.remove_children()
        box.mount(*map(Item, self.items))
        self.post_message(Edited(self.field_name))


def _displayed(person: str) -> str:
    """A stored name as people write it: "First Last"."""
    try:
        return " ".join(name.display for name in parse_person_list(person))
    except InvalidPersonListError:
        return person


class LongText(TextArea):
    """Text that wraps over a few lines. `Enter` goes on; the arrows change
    field from its first and last lines."""

    BINDINGS = [Binding("up", "line(-1)", show=False), Binding("down", "line(1)", show=False)]

    def __init__(self, name: str, value: str = ""):
        super().__init__(value, id=f"field-{name}", compact=True, highlight_cursor_line=False)
        self.field_name = name

    @property
    def focus_target(self):
        return self

    @property
    def value(self) -> str:
        return self.text

    def store(self, text: str) -> None:
        self.text = text

    @on(TextArea.Changed)
    def _edited(self, event: TextArea.Changed) -> None:
        event.stop()
        self.post_message(Edited(self.field_name))

    def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            event.stop()
            event.prevent_default()   # no line break
            self.post_message(Done())

    def action_line(self, step: int) -> None:
        line = self.wrapped_document.location_to_offset(self.cursor_location).y
        if line == (0 if step < 0 else self.wrapped_document.height - 1):
            self.app.action_move(step)
        elif step < 0:
            self.action_cursor_up()
        else:
            self.action_cursor_down()


class Choice(Select, inherit_bindings=False):
    """A drop-down list. `Enter` or `Space` opens it and choosing goes on;
    the arrows change field. `value` is "" while nothing is chosen."""

    BINDINGS = [Binding("enter,space", "show_overlay", "Open list", show=False)]

    def __init__(self, name: str, options: list[tuple[str, str]], value: str = "", required: bool = False):
        if value and value not in [stored for _, stored in options]:
            options = [*options, (value, value)]   # no longer in its list: kept as it is
        super().__init__(
            [(Text(shown), stored) for shown, stored in options], id=f"field-{name}",
            prompt="choose" if required else "default", value=value or Select.NULL,
        )
        self.field_name = name

    @property
    def focus_target(self):
        return self

    @property
    def text(self) -> str:
        return "" if self.is_blank() else str(self.value)

    def store(self, text: str) -> None:
        if text and text not in [stored for _, stored in self._options]:
            return   # not one of its choices
        self.value = text or Select.NULL

    @on(Select.Changed)
    def _edited(self, event: Select.Changed) -> None:
        event.stop()
        self.post_message(Edited(self.field_name))

    @on(SelectOverlay.UpdateSelection)
    def _chosen(self, event: SelectOverlay.UpdateSelection) -> None:
        event.stop()
        event.prevent_default()
        self.value = self._options[event.option_index][1]
        self.screen.set_focus(self)
        self.expanded = False
        self.post_message(Edited(self.field_name))           # first: it can change what comes next
        self.call_after_refresh(self.post_message, Done())   # once the list is gone


def control_value(control) -> str:
    """The text a control would store."""
    return control.text if isinstance(control, Choice) else control.value


class FieldRow(Horizontal):
    """A field's label, its control and the note under it."""

    def __init__(self, name: str, control):
        super().__init__(id=f"row-{name}", classes="row")
        self.field_name = name
        self.control = control
        self._label = Label("", classes="name", markup=False)
        self._note = Label("", classes="note", markup=False)

    def compose(self):
        yield self._label
        with Vertical(classes="field"):
            yield self.control
            if isinstance(self.control, TextField):
                yield self.control.list
            yield self._note

    def set_label(self, text: str) -> None:
        self._label.update(text)

    def set_note(self, text: str, error: bool = False) -> None:
        self._note.update(text)
        self._note.display = bool(text)
        self._note.set_class(error, "error")

    @property
    def note(self) -> str:
        return str(self._note.content)


class Ask(ModalScreen[str]):
    """A question over the form. Gives back the id of the chosen answer;
    `Esc` gives the first one, which never changes anything."""

    BINDINGS = [
        Binding("escape", "back", show=False),
        Binding("left,up", "app.focus_previous", show=False),
        Binding("right,down", "app.focus_next", show=False),
    ]

    def __init__(self, text: str, answers: list[tuple[str, str]], back: str | None = None):
        super().__init__()
        self._text = text
        self._answers = answers
        self._back = back if back is not None else answers[0][0]

    def compose(self):
        with Vertical(id="ask"):
            yield Label(self._text, markup=False)
            with Horizontal():
                for position, (answer, label) in enumerate(self._answers):
                    yield Button(label, id=answer, variant="default" if position else "primary")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id)

    def action_back(self) -> None:
        self.dismiss(self._back)


class NamePanel(ModalScreen[dict[str, str] | None]):
    """What to write about a new name: one line per field. Gives back the
    values, or None when skipped. `check` returns why values can't be kept."""

    BINDINGS = [
        Binding("escape", "skip", show=False),
        Binding("down,tab", "app.focus_next", show=False),
        Binding("up,shift+tab", "app.focus_previous", show=False),
    ]

    def __init__(
        self, title: str, controls: list[tuple[str, TextField | Choice]],
        check: Callable[[dict[str, str]], str | None] = lambda values: None,
    ):
        super().__init__()
        self._title = title
        self._controls = controls
        self._check = check
        self._problem = Label("", id="problem", markup=False)

    def compose(self):
        with Vertical(id="names"):
            yield Label(self._title, markup=False)
            for label, control in self._controls:
                row = FieldRow(control.field_name, control)
                row.set_label(label)
                yield row
            yield self._problem
            with Horizontal():
                yield Button("Add", id="add", variant="primary")
                yield Button("Skip", id="skip")

    def on_mount(self) -> None:
        self.set_focus(self._controls[0][1])

    def control(self, name: str):
        return next(control for _, control in self._controls if control.field_name == name)

    def values(self) -> dict[str, str]:
        return {control.field_name: control_value(control).strip() for _, control in self._controls}

    @on(Edited)
    def _edited(self, event: Edited) -> None:
        event.stop()   # not one of the form's fields

    @on(Done)
    def _go_on(self, event: Done) -> None:
        event.stop()
        controls = [control for _, control in self._controls]
        here = next((i for i, control in enumerate(controls) if control is self.focused), len(controls) - 1)
        if here + 1 < len(controls):
            self.set_focus(controls[here + 1])
        else:
            self.accept()

    def accept(self) -> None:
        values = self.values()
        problem = self._check(values)
        if problem:
            self._problem.update(f"{problem}, or Esc to skip.")
            self._problem.display = True
        else:
            self.dismiss(values)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.accept() if event.button.id == "add" else self.action_skip()

    def action_skip(self) -> None:
        self.dismiss(None)
