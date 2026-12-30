"""Decide which found items are still open. Every closed item keeps the reason, shown by --settled."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .find import find, tidy
from .transcripts import Session, ToolQuestion

ORDER = {"question": 0, "permission": 0, "you": 1, "later": 2, "offer": 3}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,40}|[가-\ud7a3]{2,20}")
COMMON = set(
    "the and for you your should shall want would like can could which what this that with from have need are not one but please add run use keep let know now yet into its it's before after then them they there here how why "
    "할까요 어느 어떤 쪽으로 주세요 알려 원하시면 필요하시면 합니다 있습니다 없습니다 하셔야 아직 직접 저는 그대로".split()
)
CODE = re.compile(r"`([^`\n]{1,200})`")
PATH = re.compile(r"(?<![\w/.:@-])(?:[\w.-]{1,80}[\\/]){0,12}[\w.-]{0,80}\.[A-Za-z][A-Za-z0-9]{0,9}\b(?![/\\])")
DELETE = re.compile(r"\b(?:delete|remove|drop)\b|지울|지워|삭제", re.I)
MAKE = re.compile(r"\b(?:add|create|write|fill|put|set|edit|update|enter|paste|save)\b|추가|만들|작성|넣어|입력|채워|수정|저장", re.I)
COMMIT = re.compile(r"\bcommit\b|커밋", re.I)
PUSH = re.compile(r"\bpush\b|푸시", re.I)
STUCK = re.compile(r"permission|denied|refus|block|not allowed|approv|could ?n[o']t|unable|권한|거부|승인|막[혔혀]|차단|못", re.I)
SLACK = 60  # seconds: a file written while the message was being written settles nothing


@dataclass
class Item:
    kind: str
    text: str
    at: float
    session: str
    name: str
    project: str
    folder: str
    context: str = ""
    choices: list[str] = field(default_factory=list)
    recommended: str = ""
    settled: str = ""
    source: str = "message"  # message, tool, refusal
    ids: set[str] = field(default_factory=set)

    @property
    def key(self) -> str:
        return hashlib.sha256(f"{self.session}\n{self.kind}\n{self.text}".encode()).hexdigest()[:10]


def _item(s: Session, kind: str, text: str, at: float, ids: set[str], **more: object) -> Item:
    return Item(kind, text, at, s.id, tidy(s.name, 80), tidy(s.project, 60), s.folder, ids=ids, **more)  # type: ignore[arg-type]


def _asked_by_tool(s: Session, q: ToolQuestion) -> list[Item]:
    out = []
    for one in q.questions:
        options = [o for o in one.get("options") or [] if isinstance(o, dict)] if isinstance(one.get("options"), list) else []
        labels = [tidy(str(o.get("label", "")), 200) for o in options]
        best = [x for x in labels if re.search(r"recommended|추천|권장", x, re.I)]
        clean = [re.sub(r"\s?\((?:recommended|추천|권장)\)", "", x, flags=re.I) for x in labels]
        pick = clean[labels.index(best[0])] if len(best) == 1 else ""
        out.append(_item(s, "question", tidy(str(one["question"])), q.at, q.ids, choices=clean, recommended=pick, source="tool"))
    return out


def replied(sessions: list[Session], since: float = 0.0) -> list[Item]:
    """Questions and requests that left the sheet only because the person wrote something later in the session."""
    out: dict[tuple[str, float], Item] = {}  # a copied session holds the same message at the same time
    for s in sessions:
        for asked, wrote in [] if s.automated else s.replied:
            if asked.at < since:
                continue
            if isinstance(asked, ToolQuestion):
                items = _asked_by_tool(s, asked)
            else:
                items = [_item(s, f.kind, f.text, asked.at, asked.ids, choices=f.choices, recommended=f.recommended) for f in find(asked.text) if f.kind in ("question", "you")]
            for i in items:
                i.settled = f"you wrote next: {tidy(wrote, 80)}" if wrote else "you answered another question next"
                out.setdefault((i.text, i.at), i)
    return sorted(out.values(), key=lambda i: (i.at, i.session))


def items_of(s: Session) -> list[Item]:
    out = [i for q in s.tool_questions for i in _asked_by_tool(s, q)]
    end = s.turns[-1].text if s.turns else ""
    stuck = [r for r in s.refusals if r.by_person or STUCK.search(end)]
    if stuck:
        first = stuck[0]
        more = f" (and {len(stuck) - 1} more)" if len(stuck) > 1 else ""
        out.append(_item(s, "permission", tidy(f"{first.tool or 'A tool'} was refused: {tidy(first.target, 200) or 'no details'}{more}"), first.at, set().union(*(r.ids for r in stuck)), source="refusal", context=tidy(end, 240)))
    for t in s.turns:
        # "Not finished yet" in an earlier turn is out of date once the agent has written again.
        found = [f for f in find(t.text) if f.kind != "later" or t is s.turns[-1]]
        out += [_item(s, f.kind, f.text, t.at, t.ids, context=f.context, choices=f.choices, recommended=f.recommended) for f in found]
    last: dict[tuple[str, str], Item] = {}
    for i in out:  # the same thing asked again in a later turn is one item, with the age of the first
        if (i.kind, i.text) not in last:
            last[(i.kind, i.text)] = i
    return list(last.values())


@lru_cache(maxsize=20_000)
def words(text: str) -> frozenset[str]:
    """Telling words. Korean endings change, so only the first two syllables of a Korean word count."""
    found = (m.lower() for m in WORD.findall(text))
    return frozenset(w[:2] if w[0] >= "가" else w for w in found if w not in COMMON)


def _covered(item: Item, prompt: str) -> bool:
    mine = words(item.text)
    hit = len(mine & words(prompt))
    return hit >= 3 and hit / len(mine) >= 0.6


def _paths(item: Item) -> list[Path]:
    base = Path(item.folder)
    found = []
    named = [c for c in CODE.findall(item.text) if " " not in c.strip()] + PATH.findall(CODE.sub(" ", item.text))
    for n in named:
        if re.search(r"[./\\]", n) and not n.startswith(("http", "~", "-", "//", "\\\\")) and ".." not in n:
            found.append(base / n)
    return found


def _reflog_after(folder: Path, pattern: str, word: str, at: float) -> bool:
    """Read git's own log files. No git command is run in the project."""
    for log in list(folder.glob(pattern))[:50]:
        try:
            tail = log.read_bytes()[-4000:].decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        for line in tail:
            m = re.search(r" (\d{9,11}) [+-]\d{4}\t(.*)", line)
            if m and int(m[1]) > at and m[2].startswith(word):
                return True
    return False


def _by_files(item: Item) -> str:
    if item.kind in ("offer", "permission") or not item.folder or not os.path.isdir(item.folder):
        return ""
    folder = Path(item.folder)
    if PUSH.search(item.text) and _reflog_after(folder, ".git/logs/refs/remotes/*/*", "update by push", item.at):
        return "pushed since"
    if COMMIT.search(item.text) and not PUSH.search(item.text) and _reflog_after(folder, ".git/logs/HEAD", "commit", item.at):
        return "committed since"
    try:
        paths = _paths(item)
        if DELETE.search(item.text):
            # A bare name may live in any subfolder, so only a path with a folder in it is believed.
            if len(paths) == 1 and paths[0].parent != folder and paths[0].parent.is_dir() and not paths[0].exists():
                return "the file is gone"
        elif item.kind in ("you", "later") and MAKE.search(item.text):
            if paths and all(p.is_file() and p.stat().st_mtime > item.at + SLACK for p in paths):
                return "the file was changed since"
    except (OSError, ValueError):
        pass
    return ""


def collect(sessions: list[Session]) -> list[Item]:
    """All items, open and settled, most blocking first and then longest waiting."""
    people = [s for s in sessions if not s.automated]
    items = [i for s in people for i in items_of(s)]
    open_ids = {s.id: set().union(*(t.ids for t in s.turns), *(q.ids for q in s.tool_questions), *(r.ids for r in s.refusals)) for s in people}
    by_folder: dict[str, list[Session]] = {}
    for s in people:
        by_folder.setdefault(s.folder, []).append(s)
    for i in items:
        # A resumed or forked session can copy the conversation into a second file.
        copies = [s for s in people if s.id != i.session and i.ids & s.ids]
        mine = next(s for s in people if s.id == i.session)
        if any(not (i.ids & open_ids[s.id]) for s in copies):
            i.settled = "answered in a copy of this session"
        elif any((s.last, s.id) > (mine.last, mine.id) for s in copies):
            i.settled = "listed under a newer copy of this session"
        elif any(at > i.at and _covered(i, text) for s in by_folder[i.folder] if s.id != i.session for at, text in s.prompts):
            i.settled = "taken up in a later session in the same folder"
        else:
            i.settled = _by_files(i)
    return sorted(items, key=lambda i: (ORDER[i.kind], i.at, i.session))
