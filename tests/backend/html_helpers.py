"""Assert on rendered HTML independently of how the templates are formatted.

djLint wraps long tags across lines; whitespace between attributes, and between
words of template text, is insignificant to the browser.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser


def tags_normalized(html: str) -> str:
    """Collapse whitespace inside tags, where wrapped attributes are insignificant."""
    return re.sub(r"<[^<>]+>", lambda tag: re.sub(r"\s+", " ", tag.group(0)), html)


def text_normalized(html: str) -> str:
    """Collapse every whitespace run, for assertions on wrapped template text."""
    return re.sub(r"\s+", " ", html)


class _FormReader(HTMLParser):
    """Collects the successful controls of one <form> the way a browser would submit
    them.
    """

    def __init__(self, form_id: str) -> None:
        super().__init__()
        self.form_id = form_id
        self.inside = False
        self.data: dict[str, list[str]] = {}
        self._select: str | None = None
        self._select_multiple = False
        self._first_option: str | None = None
        self._textarea: str | None = None
        self._buffer = ""

    def _add(self, name: str, value: str) -> None:
        self.data.setdefault(name, []).append(value)

    def handle_starttag(self, tag, attrs):
        a = {key: (value or "") for key, value in attrs}
        if tag == "form":
            self.inside = a.get("id") == self.form_id
            return
        if (
            not self.inside
            or "disabled" in a
            or not a.get("name", "")
            and tag != "option"
        ):
            return
        name = a.get("name", "")
        if tag == "input":
            kind = a.get("type", "text").lower()
            if kind in {"submit", "button", "image", "file", "reset"}:
                return
            if kind in {"checkbox", "radio"} and "checked" not in a:
                return
            self._add(name, a.get("value", "on" if kind == "checkbox" else ""))
        elif tag == "select":
            self._select, self._select_multiple = name, "multiple" in a
            self._first_option = None
        elif tag == "option" and self._select:
            value = a.get("value", "")
            if self._first_option is None:
                self._first_option = value
            if "selected" in a:
                self._add(self._select, value)
        elif tag == "textarea":
            self._textarea, self._buffer = name, ""

    def handle_data(self, data):
        if self._textarea:
            self._buffer += data

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        elif tag == "select" and self._select:
            if (
                not self._select_multiple
                and self._select not in self.data
                and self._first_option is not None
            ):
                self._add(self._select, self._first_option)
            self._select = None
        elif tag == "textarea" and self._textarea:
            self._add(self._textarea, self._buffer.lstrip("\n"))
            self._textarea = None


def payload(response, form_id: str, **overrides: str) -> dict[str, str | list[str]]:
    """Return payload."""
    reader = _FormReader(form_id)
    reader.feed(response.content.decode())
    data: dict[str, str | list[str]] = {
        name: values if len(values) > 1 else values[0]
        for name, values in reader.data.items()
    }
    data.update(overrides)
    return data
