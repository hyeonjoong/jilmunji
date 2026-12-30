"""Read Claude Code transcripts (~/.claude/projects/*/*.jsonl). Nothing is ever written there."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .find import hide_secrets

# Calls that keep a list or send a note. Text written before them can still be the end of the turn.
BOOKKEEPING = {"TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "PushNotification"}
# Typing these is not an answer to a question.
NOT_REPLIES = set(
    "clear compact model exit quit cost context status usage config resume rename help login effort fast permissions mcp hooks export "
    "copy bg logout doctor memory agents theme vim plugin tasks add-dir ide stats color release-notes statusline keybindings feedback bug".split()
)
COMMAND = re.compile(r"<command-name>/?([\w:-]+)")
MACHINE = ("<task-notification", "<system-reminder", "<local-command", "<scheduled-task", "<bash-", "[Request interrupted")
REFUSED = re.compile(r"The user doesn't want to|Permission to use|has been denied|requires approval|haven't granted", re.I)
NO_ANSWER = re.compile(r"The user doesn't want to|did not answer|didn't answer|no response|timed out|was dismissed", re.I)
ANSWERED = re.compile(r"(?:User has|Your questions have been) answered", re.I)
WITH_WORDS = "the user said:"  # a refusal in which the person wrote what to do instead
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")  # never starts with "-": it is printed after --resume


@dataclass
class Turn:
    """What the agent said last before it stopped."""

    at: float
    text: str
    ids: set[str]


@dataclass
class ToolQuestion:
    at: float
    questions: list[dict]
    ids: set[str]


@dataclass
class Refusal:
    at: float
    tool: str
    target: str
    by_person: bool
    ids: set[str]


@dataclass
class Session:
    id: str
    folder: str = ""
    title: str = ""
    first_prompt: str = ""
    automated: bool = False
    last: float = 0.0
    turns: list[Turn] = field(default_factory=list)  # since the person last replied
    tool_questions: list[ToolQuestion] = field(default_factory=list)
    refusals: list[Refusal] = field(default_factory=list)
    replied: list[tuple[Turn | ToolQuestion, str]] = field(default_factory=list)  # before a later message, with that message
    prompts: list[tuple[float, str]] = field(default_factory=list)
    ids: set[str] = field(default_factory=set)

    @property
    def project(self) -> str:
        return re.split(r"[\\/]", self.folder.rstrip("\\/"))[-1] or "unknown"

    @property
    def name(self) -> str:
        return self.title or self.first_prompt or self.id


def projects_dir() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base) if base else Path.home() / ".claude") / "projects"


def _time(v: object) -> float:
    try:
        return datetime.fromisoformat(str(v)).timestamp()
    except (ValueError, OverflowError, OSError):
        return 0.0


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(x.get("text", "")) for x in content if isinstance(x, dict) and x.get("type") == "text")
    return ""


def _origin(d: dict) -> str:
    v = d.get("turnOrigin") or d.get("origin")
    return str(v.get("kind", "")) if isinstance(v, dict) else str(v or "")


def _is_reply(origin: str, text: str) -> bool:
    if origin and origin != "human":
        return False
    s = text.lstrip()
    if m := COMMAND.search(s[:300]):
        return m.group(1) not in NOT_REPLIES
    return bool(s) and not s.startswith(MACHINE)


def _target(tool_input: object) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for k in ("command", "file_path", "notebook_path", "url", "path", "query"):
        if isinstance(tool_input.get(k), str):
            return tool_input[k]
    return ""


class _Reader:
    def __init__(self, session: Session):
        self.s = session
        self.said: list[str] = []
        self.said_at = 0.0
        self.said_ids: set[str] = set()
        self.calls: dict[str, tuple[str, str, object, set[str]]] = {}
        self.origins: set[str] = set()
        self.entry = ""
        self.inherited = False

    def end_turn(self) -> None:
        text = "\n\n".join(self.said).strip()
        if text:
            self.s.turns.append(Turn(self.said_at, text, set(self.said_ids)))
        self.said, self.said_ids = [], set()

    def reply(self, at: float, text: str) -> None:
        """The person wrote something. Everything before it counts as answered."""
        s = self.s
        s.replied += [(x, text) for x in [*s.turns, *s.tool_questions]]
        self.said, self.said_ids = [], set()
        s.turns, s.tool_questions, s.refusals = [], [], []
        if text:
            s.prompts.append((at, text[:4000]))
            s.first_prompt = s.first_prompt or hide_secrets(" ".join(text[:4000].split()))[:60]

    def record(self, d: dict) -> None:
        s, kind = self.s, d.get("type")
        if kind == "custom-title" and d.get("customTitle"):
            s.title = str(d["customTitle"])
        elif kind == "ai-title" and not s.title and d.get("aiTitle"):
            s.title = str(d["aiTitle"])
        if d.get("isSidechain"):
            return
        at = _time(d.get("timestamp"))
        if kind in ("user", "assistant"):
            s.last = max(s.last, at)
            s.folder = s.folder or str(d.get("cwd") or "")
            self.entry = self.entry or str(d.get("entrypoint") or "")
            self.inherited = self.inherited or bool(d.get("entrypointInherited"))
        if kind == "attachment":
            a = d.get("attachment")
            if isinstance(a, dict) and a.get("type") == "queued_command" and a.get("commandMode") == "prompt":
                text = _text(a.get("prompt"))
                if _is_reply(_origin(a), text):
                    self.end_turn()
                    self.reply(at, text)
        elif kind == "assistant" and not d.get("isApiErrorMessage"):
            self.assistant(d, at)
        elif kind == "user" and not d.get("isMeta") and not d.get("isCompactSummary"):
            self.user(d, at)

    def assistant(self, d: dict, at: float) -> None:
        m = d.get("message")
        if not isinstance(m, dict):
            return
        ids = {str(x) for x in (m.get("id"), d.get("uuid")) if x}
        self.s.ids |= ids
        content = m.get("content")
        for x in content if isinstance(content, list) else [{"type": "text", "text": content}]:
            if not isinstance(x, dict):
                continue
            if x.get("type") == "text" and isinstance(x.get("text"), str) and x["text"].strip():
                self.said.append(x["text"])
                self.said_at = at
                self.said_ids |= ids
            elif x.get("type") == "tool_use":
                tool = str(x.get("name", ""))
                if tool not in BOOKKEEPING:
                    self.said, self.said_ids = [], set()
                self.calls[str(x.get("id"))] = (tool, _target(x.get("input")), x.get("input"), ids)
                if tool == "AskUserQuestion":
                    qs = x["input"].get("questions") if isinstance(x.get("input"), dict) else None
                    qs = [q for q in qs if isinstance(q, dict) and q.get("question")] if isinstance(qs, list) else []
                    self.s.tool_questions.append(ToolQuestion(at, qs or [{"question": "(a question that could not be read)"}], ids | {str(x.get("id"))}))

    def user(self, d: dict, at: float) -> None:
        content = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
        results = [x for x in content if isinstance(x, dict) and x.get("type") == "tool_result"] if isinstance(content, list) else []
        for x in results:
            self.result(d, x, at)
        if results:
            return
        text, origin = _text(content), _origin(d)
        if not text and isinstance(content, list) and content:
            text = "(attachment)"  # a picture alone is a reply too
        self.origins.add(origin)
        self.end_turn()
        if _is_reply(origin, text):
            self.reply(at, text)

    def result(self, d: dict, x: dict, at: float) -> None:
        tool, target, _, ids = self.calls.pop(str(x.get("tool_use_id")), ("", "", None, set()))
        s = self.s
        said = x.get("content") if isinstance(x.get("content"), str) else _text(x.get("content"))
        words = said.partition(WITH_WORDS)[2].strip() if x.get("is_error") and "The user doesn't want to" in said[:400] else ""
        if words:
            self.reply(at, words)
            return
        if tool == "AskUserQuestion":
            if not x.get("is_error") and (ANSWERED.match(said) or not NO_ANSWER.search(said[:400])):
                s.tool_questions = [q for q in s.tool_questions if str(x.get("tool_use_id")) not in q.ids]  # this one has its answer
                self.reply(at, "")
            return
        choice = d.get("permissionDecision")
        choice = choice if isinstance(choice, dict) else {}
        if x.get("is_error") and (choice.get("decision") == "reject" or REFUSED.search(said[:400])):
            by_person = "The user doesn't want to" in said[:400] or str(choice.get("source", "")).startswith("user")
            s.refusals.append(Refusal(at, tool, target, by_person, ids))
        elif not x.get("is_error"):
            s.refusals = [r for r in s.refusals if (r.tool, r.target) != (tool, target)]

    def close(self) -> Session:
        self.end_turn()
        if "human" not in self.origins:
            started = self.origins & {"sdk", "scheduled"}
            old_scheduled = not self.s.prompts and self.origins
            self.s.automated = bool(started or self.inherited or self.entry.startswith("sdk") or old_scheduled)
        return self.s


def _plainly_automated(path: Path) -> bool:
    """Started by a program, with no sign of a person anywhere. Saves parsing the whole file."""
    started = False
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"human"' in line:
                return False
            if not started and '"user"' in line:
                try:
                    d = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(d, dict) and d.get("type") == "user" and not d.get("isMeta"):
                    started = bool(d.get("entrypointInherited")) or str(d.get("entrypoint")).startswith("sdk") or _origin(d) in ("sdk", "scheduled")
                    if not started:
                        return False
    return started


def read_session(path: Path) -> Session:
    if _plainly_automated(path):
        return Session(path.stem, automated=True)
    r = _Reader(Session(path.stem))
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not any(k in line for k in ('"user"', '"assistant"', "queued_command", "-title")):
                continue
            try:
                d = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(d, dict):
                r.record(d)
    return r.close()


def read_all(root: Path, since: float = 0.0) -> tuple[list[Session], int]:
    """Every session changed after a time, and how many files could not be read."""
    out, bad = [], 0
    for path in sorted(root.glob("*/*.jsonl")):
        try:
            if path.stat().st_mtime >= since and SAFE_ID.fullmatch(path.stem):
                out.append(read_session(path))
        except OSError:
            bad += 1
    return out, bad
