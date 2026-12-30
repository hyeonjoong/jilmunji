"""Command line."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import __version__
from .settle import Item, collect, replied
from .sheet import Sheet, age, as_data, as_html, as_markdown, as_text, back, choice_lines, code_md, plain_md
from .transcripts import projects_dir, read_all

DAY = 86400


class UserError(Exception):
    pass


def state_file() -> Path:
    base = os.environ.get("JILMUNJI_HOME")
    return (Path(base) if base else Path.home() / ".jilmunji") / "state.json"


def load_state() -> dict:
    f = state_file()
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"done": {}, "last": []}
    except (OSError, ValueError) as e:
        raise UserError(f"{f} cannot be read ({e}). Fix it, or move it away to start without done marks.") from e
    if not isinstance(d, dict) or not isinstance(d.get("done"), dict) or not isinstance(d.get("last"), list):
        raise UserError(f"{f} does not look like a jilmunji state file. Move it away to start without done marks.")
    return d


def save_state(state: dict) -> None:
    """The file holds text from private sessions, so only the owner may read it (Windows keeps the rights of the home folder)."""
    f = state_file()
    if not f.parent.is_dir():
        f.parent.mkdir(parents=True, mode=0o700)
    tmp = f.with_name(f"state.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            json.dump(state, out, ensure_ascii=False, indent=1)
        tmp.replace(f)
    finally:
        tmp.unlink(missing_ok=True)


def forget(args: argparse.Namespace) -> int:
    f = state_file()
    if not f.exists():
        print(f"Nothing is stored: {f} does not exist.")
        return 0
    f.unlink()
    print(f"Deleted {f}: the last sheet and all done marks. Items marked done will be listed again.")
    return 0


def build(args: argparse.Namespace, state: dict) -> Sheet:
    root = Path(args.projects) if args.projects else projects_dir()
    if not root.is_dir():
        raise UserError(f"No transcripts found: {root} is not a folder. Use --projects to name another one.")
    now = time.time()
    since = 0.0 if args.all else now - args.days * DAY
    sessions, bad = read_all(root, since)
    items = [i for i in collect(sessions) if i.at >= since]
    still = [i for i in items if not i.settled]
    period = "all time" if args.all else f"last {args.days:g} day{'' if args.days == 1 else 's'}"
    automated = sum(s.automated for s in sessions)
    shown = [i for i in still if i.key not in state["done"]]
    people = sum(not s.automated and s.last >= since for s in sessions)  # a file can change without a new message
    return Sheet(shown, [i for i in items if i.settled], now, period, people, automated, len(still) - len(shown), bad, replied(sessions, since))


def new_file(path: Path) -> Path:
    if path.exists():
        raise UserError(f"{path} already exists and was not changed. Choose another name with -o.")
    if not path.parent.is_dir():
        raise UserError(f"The folder {path.parent} does not exist.")
    return path


def write_new(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text)


def show(args: argparse.Namespace) -> int:
    target = new_file(Path(args.output)) if args.output else None
    sheet = build(args, load_state())
    if args.json:
        text = json.dumps(as_data(sheet, args.settled, args.replied), ensure_ascii=False, indent=2) + "\n"
    elif args.html:
        text = as_html(sheet, args.settled, args.replied)
    elif args.md:
        text = as_markdown(sheet, args.settled, args.replied)
    else:
        text = as_text(sheet, args.settled, args.replied) + "\n"
    if target:
        write_new(target, text)
    # Saved before printing, so that the numbers are right even when "| head" closes the pipe early.
    # Read again first: a "done" in another window during a long read must not be lost.
    try:
        save_state(load_state() | {"last": [[i.key, i.text] for i in sheet.items]})
    except OSError as e:
        print(f"jilmunji: the numbers of this sheet could not be stored, so do not use them with done ({e})", file=sys.stderr)
    sys.stdout.write(f"Wrote {target}\n" if target else text)
    sys.stdout.flush()
    return 0


def done_text(value: object) -> str:
    """0.1.0 stored only the time."""
    return str(value[1]) if isinstance(value, list) and len(value) == 2 else "(marked by version 0.1.0, which did not store the text)"


def done(args: argparse.Namespace) -> int:
    state = load_state()
    if not args.which:
        for key, value in state["done"].items():
            print(f"{key}  {done_text(value)}")
        print("To put one back: jilmunji done ID --undo" if state["done"] else "Nothing is marked done.")
        return 0
    last = [x for x in state["last"] if isinstance(x, list) and len(x) == 2]
    picked = []
    for word in args.which:
        hit = last[int(word) - 1] if word.isascii() and word.isdigit() and len(word) < 6 and 1 <= int(word) <= len(last) else next((x for x in last if x[0] == word), None)
        if hit is None and args.undo and word in state["done"]:
            hit = [word, done_text(state["done"][word])]
        if args.undo and (hit is None or hit[0] not in state["done"]):
            raise UserError(f"Item {word} of the last sheet is not marked done. Nothing was changed. Run jilmunji done to list the done items with their ids, then jilmunji done ID --undo.")
        if hit is None:
            raise UserError(f"There is no item {word} on the last sheet, which has {len(last)}. Nothing was changed. Run jilmunji to see the numbers.")
        picked.append(hit)
    for key, text in picked:
        if args.undo:
            state["done"].pop(key, None)
        else:
            state["done"][key] = [int(time.time()), text]
        print(f"{'Back on the sheet' if args.undo else 'Done'}: {text}")
    save_state(state)
    return 0


def answers_markdown(answers: list[tuple[Item, str]]) -> str:
    """One block per session. The text under each command is ready to paste."""
    out = ["# Answers"]
    by_session: dict[str, list[tuple[Item, str]]] = {}
    for i, a in answers:
        by_session.setdefault(i.session, []).append((i, a))
    for rows in by_session.values():
        first = rows[0][0]
        block = []
        for i, a in rows:
            lead = {"question": "You asked", "permission": "Still open", "you": "You left this to me", "later": "You left this for later", "offer": "You offered"}[i.kind]
            block += [f"{lead}: {i.text}", f"My answer: {a}", ""]
        fence = "`" * 3
        while fence in "\n".join(block):
            fence += "`"
        out += ["", f"## {plain_md(first.project)} / {plain_md(first.name)}", "", code_md(back(first)), "", f"{fence}text", *block[:-1], fence]
    return "\n".join(out) + "\n"


def answer(args: argparse.Namespace) -> int:
    target = new_file(Path(args.output or time.strftime("jilmunji-answers-%Y-%m-%d-%H%M%S.md")))
    sheet = build(args, load_state())
    items = [i for i in sheet.items if args.offers or i.kind != "offer"]
    if not items:
        print("Nothing is waiting.")
        return 0
    print(f"{len(items)} items. Type an answer or the number of a choice. Enter skips, q stops and writes what you have.")
    answers = []
    for n, i in enumerate(items, 1):
        print(f"\n{n} of {len(items)}. {i.project} / {i.name}, {age(sheet.now - i.at)}")
        if i.context:
            print(f"  before it: {i.context}")
        print(f"  {i.text}")
        for line in choice_lines(i):
            print(f"    {line}")
        try:
            said = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if said.lower() == "q":
            break
        if said.isascii() and said.isdigit() and len(said) < 3 and 1 <= int(said) <= len(i.choices):
            said = i.choices[int(said) - 1]
        if said:
            answers.append((i, said))
    if not answers:
        print("No answers, so no file was written.")
        return 0
    write_new(target, answers_markdown(answers))
    print(f"Wrote {len(answers)} answer{'' if len(answers) == 1 else 's'} to {target}. Nothing was sent. An item leaves the sheet once you have replied in its session.")
    return 0


def days(text: str) -> float:
    v = float(text)
    if not 0 < v <= 36500:
        raise ValueError
    return v


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    period = argparse.ArgumentParser(add_help=False)
    period.add_argument("--all", action="store_true", default=argparse.SUPPRESS, help="every session, not only the last 7 days")
    period.add_argument("--days", type=days, default=argparse.SUPPRESS, metavar="N", help="look back N days (7)")
    period.add_argument("--projects", metavar="FOLDER", default=argparse.SUPPRESS, help="transcript folder (~/.claude/projects)")
    period.add_argument("-o", "--output", metavar="FILE", default=argparse.SUPPRESS, help="write to a new file")
    p = argparse.ArgumentParser(prog="jilmunji", description="One sheet of every question your Claude Code sessions still wait on.", parents=[period])
    p.add_argument("--version", action="version", version=f"jilmunji {__version__}")
    form = p.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true")
    form.add_argument("--md", action="store_true", help="Markdown")
    form.add_argument("--html", action="store_true", help="a page for the browser")
    p.add_argument("--settled", action="store_true", help="also list what was left out as settled, with the reason")
    p.add_argument("--replied", action="store_true", help="also list earlier questions that count as answered because you wrote later in the same session")
    sub = p.add_subparsers(dest="action")
    sub.add_parser("forget", help="delete the stored sheet and all done marks")
    d = sub.add_parser("done", help="take items off the sheet by number or id. Without a number: list the done items")
    d.add_argument("which", nargs="*", metavar="N", help="number on the last sheet, or id")
    d.add_argument("--undo", action="store_true", help="put them back")
    a = sub.add_parser("answer", parents=[period], help="go through the items and write your answers to a file")
    a.add_argument("--offers", action="store_true", help="ask about offers too")
    args = p.parse_args(argv)
    for name, value in (("all", False), ("days", 7.0), ("projects", None), ("output", None)):
        if not hasattr(args, name):
            setattr(args, name, value)
    try:
        return {"done": done, "answer": answer, "forget": forget}.get(args.action, show)(args)
    except BrokenPipeError:  # "| head" has read enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (UserError, OSError) as e:
        print(f"jilmunji: {e}", file=sys.stderr)
        return 1
