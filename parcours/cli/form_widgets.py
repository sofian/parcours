"""The entry form's widgets: one control per kind of field, the line that
holds it, and the question box (see `form.py`). Every control has a
`field_name` and a `value`, and tells the form what happens to it with
the two messages below."""

from rich.text import Text
from textual import events, on
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, TextArea
from textual.widgets._select import SelectOverlay

YES_NO = [("yes", "true"), ("no", "false")]


class Edited(Message):
    """A control's value changed, typed or not."""

    def __init__(self, name: str):
        super().__init__()
        self.field_name = name


class Done(Message):
    """The user is finished with a control: go to the next one."""


class TextField(Input):
    """One line of text. `Enter` keeps it as typed and goes on."""

    BINDINGS = [Binding("enter", "submit", show=False)]

    def __init__(self, name: str, value: str = "", hint: str = "", id: str | None = None):
        super().__init__(value=value, placeholder=hint, id=id or f"field-{name}", select_on_focus=False)
        self.field_name = name

    @on(Input.Changed)
    def _edited(self, event: Input.Changed) -> None:
        event.stop()
        self.post_message(Edited(self.field_name))

    async def action_submit(self) -> None:
        self.post_message(Done())


class LongText(TextArea):
    """Text that wraps over a few lines. `Enter` goes on; the arrows change
    field from its first and last lines."""

    BINDINGS = [Binding("up", "line(-1)", show=False), Binding("down", "line(1)", show=False)]

    def __init__(self, name: str, value: str = ""):
        super().__init__(value, id=f"field-{name}", compact=True, highlight_cursor_line=False)
        self.field_name = name

    @property
    def value(self) -> str:
        return self.text

    @value.setter
    def value(self, text: str) -> None:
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
    def text(self) -> str:
        return "" if self.is_blank() else str(self.value)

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

    def compose(self):
        yield Label("", classes="name", markup=False)
        with Vertical(classes="field"):
            yield self.control
            yield Label("", classes="note", markup=False)

    def set_label(self, text: str) -> None:
        self.query_one(".name", Label).update(text)

    def set_note(self, text: str, error: bool = False) -> None:
        note = self.query_one(".note", Label)
        note.update(text)
        note.display = bool(text)
        note.set_class(error, "error")

    @property
    def note(self) -> str:
        return str(self.query_one(".note", Label).content)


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
