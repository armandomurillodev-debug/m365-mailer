"""Email templates: a small header block (subject, etc.) plus a Jinja2 body.

Example file::

    ---
    subject: Welcome aboard, {{ first_name }}!
    ---
    <p>Hi {{ first_name }},</p>

Placeholders use ``{{ name }}`` syntax. Any CSV column can be used, normalized to
snake_case (``Company Name`` becomes ``{{ company_name }}``). A placeholder with no
value fails the render instead of sending a blank, so typos are caught in a dry run.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, StrictUndefined, TemplateSyntaxError, UndefinedError, meta

HTML_SUFFIXES = {".html", ".htm", ".j2", ".jinja"}


class TemplateError(Exception):
    """Raised when a template can't be parsed or rendered."""


@dataclass
class RenderedEmail:
    subject: str
    body: str
    content_type: str  # "HTML" or "Text", as Graph expects


@dataclass
class EmailTemplate:
    subject: str
    body: str
    is_html: bool
    source: str = "<string>"

    @classmethod
    def from_file(cls, path: str | Path, subject: str | None = None) -> "EmailTemplate":
        path = Path(path)
        text = path.read_text(encoding="utf-8")
        headers, body = parse_front_matter(text)
        subj = subject or headers.get("subject")
        if not subj:
            raise TemplateError(
                f"{path}: no subject. Add a 'subject:' line in the --- header or pass --subject."
            )
        return cls(
            subject=subj, body=body, is_html=path.suffix.lower() in HTML_SUFFIXES, source=str(path)
        )

    def _env(self, autoescape: bool) -> Environment:
        return Environment(
            undefined=StrictUndefined, autoescape=autoescape, keep_trailing_newline=True
        )

    def placeholders(self) -> set[str]:
        """Every variable the subject and body reference."""
        env = self._env(False)
        try:
            names = meta.find_undeclared_variables(env.parse(self.subject))
            names |= meta.find_undeclared_variables(env.parse(self.body))
        except TemplateSyntaxError as exc:
            raise TemplateError(f"{self.source}: line {exc.lineno}: {exc.message}") from exc
        return names

    def render(self, context: dict[str, str]) -> RenderedEmail:
        try:
            subject = self._env(False).from_string(self.subject).render(context)
            body = self._env(self.is_html).from_string(self.body).render(context)
        except UndefinedError as exc:
            raise TemplateError(f"{self.source}: {exc.message}") from exc
        except TemplateSyntaxError as exc:
            raise TemplateError(f"{self.source}: line {exc.lineno}: {exc.message}") from exc
        # Subjects are a single line; collapse anything a CSV value smuggled in.
        subject = " ".join(subject.split())
        return RenderedEmail(subject, body, "HTML" if self.is_html else "Text")


def parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Split an optional ``---`` header of ``key: value`` lines from the body."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, text
    headers: dict[str, str] = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return headers, "".join(lines[i + 1 :])
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise TemplateError(
                f"Bad header line {i + 1}: {line.strip()!r} (expected 'key: value')"
            )
        headers[key.strip().lower()] = value.strip()
    raise TemplateError("Header block opened with '---' but never closed.")
