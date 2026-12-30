"""Print the sheet as text, Markdown, HTML or JSON."""

from __future__ import annotations

import html
import os
import re
import shlex
from dataclasses import dataclass, field

from .settle import Item

SECTIONS = [
    ("Waiting for your answer", ("question", "permission")),
    ("Only you can do these", ("you",)),
    ("Left for later by the agent", ("later",)),
    ("Offers, no answer needed", ("offer",)),
]


@dataclass
class Sheet:
    items: list[Item]
    settled: list[Item]
    now: float
    period: str
    sessions: int
    automated: int
    done: int = 0
    unreadable: int = 0
    replied: list[Item] = field(default_factory=list)


def age(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    for size, unit in ((1440, "day"), (60, "hour")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {unit}{'' if n == 1 else 's'}"
    return f"{minutes} min"


def back(item: Item) -> str:
    """The command to return to the session. It is printed and never run."""
    resume = f"claude --resume {item.session}"
    folder = "".join(c for c in item.folder if c.isprintable())
    if not folder or folder != item.folder or folder.startswith("-"):
        return resume
    if os.name == "nt":
        return f"{resume}   (in the folder {folder})"
    return f"cd {shlex.quote(folder)} && {resume}"


def counts(sheet: Sheet) -> dict[str, int]:
    return {name: sum(i.kind in kinds for i in sheet.items) for name, kinds in zip(("waiting", "yours", "later", "offers"), (k for _, k in SECTIONS), strict=True)}


def summary(sheet: Sheet) -> str:
    c = counts(sheet)
    one = f"{c['waiting']} waiting for an answer, {c['yours']} only you can do, {c['later']} left for later, {c['offers']} offers"
    two = f"{sheet.period}: {sheet.sessions} sessions read, {sheet.automated} automated runs left out, {len(sheet.settled)} settled, {sheet.done} marked done"
    two += f", {sheet.unreadable} files could not be read" if sheet.unreadable else ""
    n = len(sheet.replied)
    three = f"\n{n} earlier question{' or request counts' if n == 1 else 's and requests count'} as answered only because you wrote later in the same session (--replied lists them)" if n else ""
    return f"{one}\n{two}{three}"


def _left_out(sheet: Sheet, show_settled: bool, show_replied: bool) -> list[tuple[str, list[Item]]]:
    parts = [("Settled, not on the sheet", sheet.settled if show_settled else []), ("Followed by a later message from you, not checked", sheet.replied if show_replied else [])]
    return [(title, items) for title, items in parts if items]


def _numbered(sheet: Sheet) -> list[tuple[str, list[tuple[int, Item]]]]:
    rows = list(enumerate(sheet.items, 1))
    return [(title, part) for title, kinds in SECTIONS if (part := [(n, i) for n, i in rows if i.kind in kinds])]


def choice_lines(item: Item) -> list[str]:
    return [f"{n}) {c}{' (recommended by the agent)' if c == item.recommended else ''}" for n, c in enumerate(item.choices, 1)]


def as_text(sheet: Sheet, show_settled: bool = False, show_replied: bool = False) -> str:
    out = [summary(sheet)]
    for title, part in _numbered(sheet):
        out += ["", title]
        for n, i in part:
            out += ["", f"{n:>3}. {i.project} / {i.name}, {age(sheet.now - i.at)}", f"     {i.text}"]
            if i.context and i.kind != "offer":
                out.append(f"     before it: {i.context}")
            out += [f"       {c}" for c in choice_lines(i)]
            out.append(f"     {back(i)}")
    for title, items in _left_out(sheet, show_settled, show_replied):
        out += ["", title]
        out += [f"  - {i.project} / {i.name}: {i.text} ({i.settled})" for i in items]
    return "\n".join(out)


def plain_md(s: str) -> str:
    return re.sub(r"([\\*_\[\]<>|#])", r"\\\1", s)


def code_md(s: str) -> str:
    ticks = "`" * (max((len(m) for m in re.findall(r"`+", s)), default=0) + 1)
    return f"{ticks}{' ' if '`' in s else ''}{s}{' ' if '`' in s else ''}{ticks}"


def as_markdown(sheet: Sheet, show_settled: bool = False, show_replied: bool = False) -> str:
    out = ["# Open questions", "", *summary(sheet).splitlines()]
    for title, part in _numbered(sheet):
        out += ["", f"## {title}", ""]
        for n, i in part:
            out.append(f"{n}. {plain_md(i.text)}")
            out.append(f"   - {plain_md(i.project)} / {plain_md(i.name)}, {age(sheet.now - i.at)}")
            if i.context and i.kind != "offer":
                out.append(f"   - before it: {plain_md(i.context)}")
            out += [f"   - choice {plain_md(c)}" for c in choice_lines(i)]
            out.append(f"   - {code_md(back(i))}")
    for title, items in _left_out(sheet, show_settled, show_replied):
        out += ["", f"## {title}", ""]
        out += [f"- {plain_md(i.project)} / {plain_md(i.name)}: {plain_md(i.text)} ({plain_md(i.settled)})" for i in items]
    return "\n".join(out) + "\n"


STYLE = """:root{color-scheme:light dark;--bg:#fafaf8;--fg:#1d1d1b;--dim:#63635e;--card:#fff;--line:#dcdcd6;--mark:#0b6e4f}
@media(prefers-color-scheme:dark){:root{--bg:#171716;--fg:#ececea;--dim:#a3a39c;--card:#222220;--line:#3a3a36;--mark:#6fd3ae}}
*{box-sizing:border-box}body{margin:0 auto;padding:1rem;max-width:46rem;background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif;overflow-wrap:anywhere}
h1{font-size:1.4rem;margin:.5rem 0}h2{font-size:1.1rem;margin:1.6rem 0 .5rem}p{margin:.3rem 0}.dim{color:var(--dim);font-size:.9rem}
article{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:.8rem 1rem;margin:.6rem 0}.q{font-weight:600}
ul{margin:.4rem 0;padding-left:.6rem;list-style:none}.pick{color:var(--mark);font-weight:600}code{display:block;margin-top:.5rem;font-size:.85rem;color:var(--dim);user-select:all}"""


def as_html(sheet: Sheet, show_settled: bool = False, show_replied: bool = False) -> str:
    e = html.escape
    out = ["<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">', f"<title>Open questions</title><style>{STYLE}</style></head><body>", "<h1>Open questions</h1>"]
    out += [f'<p class="dim">{e(line)}</p>' for line in summary(sheet).splitlines()]
    for title, part in _numbered(sheet):
        out.append(f"<h2>{e(title)}</h2>")
        for n, i in part:
            out.append(f'<article><p class="dim">{n}. {e(i.project)} / {e(i.name)}, {age(sheet.now - i.at)}</p><p class="q">{e(i.text)}</p>')
            if i.context and i.kind != "offer":
                out.append(f'<p class="dim">before it: {e(i.context)}</p>')
            if i.choices:
                rows = "".join(f"<li{' class=pick' if c == i.recommended else ''}>{e(line)}</li>" for c, line in zip(i.choices, choice_lines(i), strict=True))
                out.append(f"<ul>{rows}</ul>")
            out.append(f"<code>{e(back(i))}</code></article>")
    for title, items in _left_out(sheet, show_settled, show_replied):
        out.append(f"<h2>{e(title)}</h2><ul>")
        out += [f"<li>{e(i.project)} / {e(i.name)}: {e(i.text)} ({e(i.settled)})</li>" for i in items]
        out.append("</ul>")
    return "\n".join([*out, "</body></html>"]) + "\n"


def as_data(sheet: Sheet, show_settled: bool = False, show_replied: bool = False) -> dict:
    def row(i: Item, n: int | None) -> dict:
        d = {"number": n, "id": i.key, "kind": i.kind, "text": i.text, "context": i.context, "choices": i.choices, "recommended": i.recommended or None}
        d |= {"project": i.project, "session_name": i.name, "session": i.session, "folder": i.folder, "asked_at": int(i.at), "age_hours": round(max(0, sheet.now - i.at) / 3600, 1), "back": back(i)}
        return d | ({"settled": i.settled} if i.settled else {})

    data = {"period": sheet.period, "sessions_read": sheet.sessions, "automated_left_out": sheet.automated, "marked_done": sheet.done, "settled_count": len(sheet.settled), "replied_count": len(sheet.replied)}
    data |= {"unreadable_files": sheet.unreadable, "counts": counts(sheet), "items": [row(i, n) for n, i in enumerate(sheet.items, 1)]}
    data |= {"settled": [row(i, None) for i in sheet.settled]} if show_settled else {}
    return data | ({"replied": [row(i, None) for i in sheet.replied]} if show_replied else {})
