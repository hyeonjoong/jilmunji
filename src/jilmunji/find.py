"""Find open questions, offers, things only the person can do, and postponed steps in one message.

Pattern matching on sentences, English and Korean. No model is called.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_TEXT = 20_000  # only the end of a very long message is read
MAX_SHOWN = 400


@dataclass
class Found:
    kind: str  # question, you, later, offer
    text: str
    context: str = ""
    choices: list[str] = field(default_factory=list)
    recommended: str = ""


I = re.IGNORECASE
LIST = re.compile(r"^[ \t]{0,12}(?:[-*+]|\d{1,2}[.)]|\(?[A-Za-z가-\ud7a3][.)])[ \t]+(?=\S)")
LABEL = re.compile(r"^[ \t]{0,12}(?:[-*+][ \t]+)?\(?(?:option |안 )?([A-Za-z]|\d{1,2}|[가-\ud7a3])\)?[.):]", I)
FENCE = re.compile(r"(`{3,}|~{3,})([^`]*)$")
END = re.compile(r"[.?!\u3002\uff1f](?=\s)")
HIDE = re.compile(r"`[^`\n]{1,300}`|\"[^\"\n]{1,300}\"|\u201c[^\u201d\n]{1,300}\u201d")

OFFER = re.compile(
    r"want me to|like me to|let me know if|happy to \w+|\banything else\b|"
    r"\bif you(?:'d| would)? (?:want|like|prefer|wish)\b[^.?!\n]{0,120}\b(?:i can|i could|i will|i'll|let me|tell me|say)\b|\bi can\b[^.?!\n]{0,120}\bif you(?:'d| would)? (?:want|like|prefer|wish)|"
    r"원하(?:시)?면|필요하(?:시)?면|드릴까요|[어아해꿔] ?볼까요|더 (?:필요|고칠)|있으(?:시)?면 (?:언제든 )?(?:알려|말씀)",
    I,
)
PROCEED = re.compile(r"(?:want|like) me to (?:continue|proceed|go ahead|start|begin)|(?:진행|계속|시작)[^.?!\n]{0,12}드릴까요", I)
ASK = re.compile(
    r"please (?:confirm|choose|pick|decide|tell me|let me know)|let me know (?:which|whether|what|how|your)|tell me (?:which|whether|what|how)|"
    r"waiting (?:for|on) your|(?:need|needs) your (?:decision|answer|approval|input|call|choice|ok)|you need to (?:decide|choose|pick)|\byour call\b|\bsay the word\b|"
    r"\bneed you to (?:decide|choose|pick|confirm|tell me)\b|\bwhat you(?:'d| would) like (?:me )?to do\b|"
    r"(?:정하|고르|선택하|결정하)셔야|(?:골라|정해|선택해|결정해|답해|승인해|확인해) ?주(?:세요|십시오|셔야|시면)|(?:확인|승인|선택|결정|답변|회신)(?:을|를)? ?부탁(?:드립니다|드려요|드리겠|합니다|해요)|지 (?:알려|말씀해) ?주시면|"
    r"괜찮으시면|도 (?:된다|좋다|괜찮다)고 (?:하시면|말씀)|맞는지 모르겠(?:습니다|어요)|(?<!면 )(?:알려|말씀해) ?주(?:세요|십시오)",
    I,
)
YOU = re.compile(
    r"(?<!what )\byou(?:'ll| will)? (?:need|have) to\b|\byou must\b|\bonly you can\b|\b(?:run|do) (?:this|it|that) yourself|^once you(?:'ve| have) \w{2,20}ed\b|"
    r"\bplease (?:run|add|log ?in|sign ?in|install|set|create|open|restart|enter|paste|upload|download|approve|grant|enable|move|delete|rotate|revoke|check|review|copy|provide|send|start|stop)\b|"
    r"(?:주|하|으|누르|가)셔야|직접 [^.?!\n]{0,40}(?:세요|십시오)|"
    r"(?:로그인|실행|설치|추가|입력|재시작|등록|발급|설정|허용|복사|삭제|검토)(?:해 ?주|하)(?:세요|십시오)|"
    r"[가-\ud7a3] ?주(?:세요|십시오)",
    I,
)
LATER = re.compile(
    r"\b(?:left|leave|leaving|saved?|postponed?|deferred|parked|skipped)\b[^.?!\n]{0,120}\b(?:later|for now|for the next|for another (?:day|time)|undone|unfinished)\b|"
    r"(?:n't| not) (?:been )?\w{2,20} (?:(?!anything)\w{2,8} )?yet\b|\bnot yet \w+|\bstill (?:to do|missing|needs?|pending|open)\b|"
    r"\bi(?:'ll| will) [^.?!\n]{0,100}\b(?:later|next time|next session|next round|follow-up)\b|\bcan wait (?:until|for)\b|"
    r"남겨 ?(?:두|뒀|둔)|나중에 [^.?!\n]{0,40}(?:하겠|할게|처리|진행)|다음 [^.?!\n]{0,12}때 [^.?!\n]{0,20}(?:하겠|할게|처리|진행)|다음(?: 세션| 번| 단계)?에 (?:하|할|처리|진행)|"
    r"아직 [^.?!\n]{0,40}(?:않았|못했|못 했|남았)|보류|미뤄|미뤘",
    I,
)
YOU_HEAD = re.compile(r"^(?:to (?:finish|complete|enable|activate|unblock)\b|on your side|your part|for you to do|직접 하실|해 주실)", I)
LATER_HEAD = re.compile(r"^(?:remaining|to ?do|next steps?|left to do|not done(?: yet)?|남은 (?:일|작업|단계)|다음 단계|할 일)[ \t]{0,3}:?", I)
STRONG = re.compile(
    r"\b(?:you|your|should i|should we|shall i|shall we|may i|can i|do i|ok(?:ay)? to|go ahead|proceed)\b|"
    r"시겠|실까요|드릴까요|싶으|할까요|둘까요|갈까요|지울까요|쓸까요",
    I,
)
RHETORIC = re.compile(r"^(?:so |and |but )?(?:why|what does (?:this|that|it) mean|what happened|what changed|how come|왜|무슨 일|그럼 왜)", I)
ANSWER = re.compile(r"^(?:because|yes|no|since|the answer|the reason|it (?:is|was|turned)|네[,. ]|예[,. ]|아니|왜냐|답은)|때문", I)
RECOMMEND = re.compile(r"recommend(?:ed|ation)?|i suggest|i'd (?:pick|go with)|i would (?:pick|go with)|추천|권장", I)
NOT_RECOMMENDED = re.compile(r"(?:\bnot|n't|\bnever)[ ](?:\w{1,20}[ ])?(?:recommend|suggest|pick|go with)|recommend(?:ed|ation)?[ ](?:is[ ])?(?:against|avoiding|not to)|(?:추천|권장|권)(?:은|을)? ?(?:하지|드리지)|비추천|비권장", I)
NOTHING = re.compile(r"\bnothing (?:needs\b|(?:else )?(?:that )?you (?:need|have) to\b|(?:is|was|has been) (?:left|postponed|deferred|skipped)\b)|(?:보류|미뤄|미룬|남겨|남은)[^.?!\n]{0,20} 없(?:습니다|어요|음)", I)
MARK = re.compile(r"[ \t]?[(\[](?:recommended|default|추천|권장)[)\]]", I)
WAIT = re.compile(r"(?:let me know|tell me) (?:when|once|if)\b", I)
NEED = re.compile(r"\b(?:can(?:'t|not)|could(?:n't| not)) (?:continue|go on|proceed|finish|start)|\b(?:i|we) need (?:to know|that|this|it)\b|\bbefore i can\b|알아야|정해져야|있어야 [^.?!\n]{0,30}(?:할 수|갈 수|진행)", I)
EITHER = re.compile(r"\bwant me to\b[^.?!\n]{0,200}\bor (?:would you|do you|should i|shall i|leave|keep|wait)\b", I)
KO_ASK = re.compile(r"(?:까요|시겠어요|시겠습니까|습니까|인가요|나요)$")
SECRET = re.compile(
    r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}|\b[sr]k_(?:live|test)_[A-Za-z0-9]{8,}|\bgh[opsur]_[A-Za-z0-9]{16,}|\bgithub_pat_[A-Za-z0-9_]{16,}|\bglpat-[A-Za-z0-9_-]{16,}|\bhf_[A-Za-z0-9]{16,}|\bnpm_[A-Za-z0-9]{16,}|"
    r"\bxox[a-z]-[A-Za-z0-9-]{10,}|\bA[KS]IA[A-Z0-9]{12,}|\bAIza[A-Za-z0-9_-]{20,}|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_.-]{10,}"
)
# The value after a telling name: password=..., "Authorization: Bearer ...", --token ...
VALUE = re.compile(r"((?:password|passwd|secret|token|api[_-]?key|access[_-]?key|비밀번호)[\"']?(?:[ \t]?[=:][ \t]?|[ \t])[\"']?(?:bearer )?|\bbearer )([^\s\"'`,;@]{6,200})", I)
IN_URL = re.compile(r"(://[^\s:/@]{0,80}:)[^\s/@]{1,200}(?=@)")
WHICH = re.compile(r"\bwhich\b|\bprefer\b|\bpick\b|\bchoose\b|어느|어떤|몇 번|골라|선택", I)


def _value(m: re.Match) -> str:
    # After a space or a colon only something with a digit in it: "the token expired" is ordinary text.
    sure = "=" in m[1] or any(c.isdigit() for c in m[2])
    return m[1] + "[hidden]" if sure else m[0]


def hide_secrets(s: str) -> str:
    """Replace keys, tokens and passwords of known shapes. Others are not recognised."""
    return IN_URL.sub(r"\1[hidden]", VALUE.sub(_value, SECRET.sub("[hidden]", s)))


def tidy(s: str, limit: int = MAX_SHOWN) -> str:
    """One line, no control characters, no Markdown bold, no known secrets, cut at a limit."""
    s = "".join(c if c.isprintable() else " " for c in s).replace("*" * 2, "")
    s = hide_secrets(" ".join(s.split()))
    return s if len(s) <= limit else s[: limit - 3].rstrip() + "..."


@dataclass
class Line:
    raw: str
    mask: str
    kind: str  # head, list, para
    block: int


def _lines(text: str) -> list[Line]:
    out, block, fence, before = [], 0, "", ""
    skip = len(text) - MAX_TEXT
    for raw in text.splitlines():
        s = raw.strip()
        cut, skip = max(0, skip), skip - len(raw) - 1
        if m := FENCE.match(s):  # also in the part that is not read, or code and text would change places
            if not fence:
                fence = m[1]
            elif m[1].startswith(fence) and not m[2].strip():
                fence = ""
            block += 1
            before = ""
            continue
        if fence or s.startswith((">", "|")) or cut > len(raw):
            continue
        raw = raw[cut:]
        s = raw.strip()
        if not s:
            if before != "list":
                block += 1
                before = ""
            continue
        kind = "head" if s.startswith("#") else "list" if LIST.match(raw) else "para"
        if kind != before:
            block += 1
        before = kind
        raw = raw.lstrip("# ") if kind == "head" else raw
        out.append(Line(raw, HIDE.sub(lambda m: "x" * len(m.group()), raw), kind, block))
    return out


def _sentences(line: Line) -> list[tuple[str, str]]:
    m = LIST.match(line.raw) if line.kind == "list" else None
    start = m.end() if m else 0
    out = []
    for cut in [x.end() for x in END.finditer(line.mask, start)] + [len(line.mask)]:
        if line.mask[start:cut].strip():
            out.append((line.raw[start:cut].strip(), line.mask[start:cut].strip().replace("*" * 2, "")))
        start = cut
    return out


def _is_question(s: str) -> bool:
    s = s.rstrip(" *_)")
    return s.endswith(("?", "\uff1f")) or bool(KO_ASK.search(s.rstrip(".")[-20:]))


def _kind(mask: str, line: Line, before: str, after: str, late: bool) -> str:
    strong = bool(STRONG.search(mask))
    if OFFER.search(mask):
        return "question" if PROCEED.search(mask) or EITHER.search(mask) else "offer"
    if _is_question(mask):
        if strong:
            return "question"
        rhetorical = line.kind == "head" or RHETORIC.match(mask) or ANSWER.search(after)
        answered_here = after and not _is_question(after) and not RECOMMEND.search(after) and not ASK.search(after) and not NEED.search(before + " " + after)
        return "question" if late and not rhetorical and not answered_here else ""
    if line.kind == "head" or NOTHING.search(mask):
        return ""
    for name, pattern in (("question", ASK), ("you", YOU), ("later", LATER)):
        if pattern.search(mask):
            return name
    return "later" if LATER_HEAD.match(mask) and ":" in mask[:20] and len(mask) > 24 else ""


def recommends(s: str) -> bool:
    return bool(RECOMMEND.search(s)) and not NOT_RECOMMENDED.search(s)


def _recommended(choices: list[str], labels: list[str], lines: list[Line]) -> str:
    marked = [c for c in choices if recommends(c)]
    if len(marked) == 1:
        return MARK.sub("", marked[0])
    said = [s for ln in lines if ln.kind != "list" for _, s in _sentences(ln) if recommends(s)]
    hits = set()
    for s in said:
        for i, label in enumerate(labels):
            if not label:
                continue
            # The exact letter, and no word after a small one: "I recommend a short test" does not name choice A.
            lab = f"(?-i:{re.escape(label)})" + ("(?! (?!(?:because|since|as|for|over)\\b)[a-z])" if label.islower() and label.isascii() else "")
            if re.search(rf"(?:recommend|suggest|pick|go with) (?:option )?{lab}\b", s, I) or re.search(rf"(?:^|\s){lab}(?:번|안)?(?:을|를|으로|로)? ?(?:추천|권)", s, I):
                hits.add(i)
    if not hits:  # by name: the first two words of the choice
        names = [" ".join(re.sub(r"^\(?\w[.):] ", "", c).split()[:2]).rstrip(":,.").casefold() for c in choices]
        hits = {i for i, name in enumerate(names) if len(name) > 3 and any(name in s.casefold() for s in said)}
    return choices[hits.pop()] if len(hits) == 1 else ""


def _choices(lines: list[Line], at: int, mask: str) -> tuple[list[str], list[str], set[int]]:
    """The list right after a question or, for "which", the nearest one before it."""

    def group(i: int) -> list[int]:
        return [j for j, ln in enumerate(lines) if ln.block == lines[i].block and ln.kind == "list"]

    picks: list[int] = []
    if at + 1 < len(lines) and lines[at + 1].kind == "list" and lines[at].kind != "list":
        picks = group(at + 1)
    if not picks and WHICH.search(mask) and lines[at].kind != "list":
        for j in range(at - 1, max(-1, at - 3), -1):
            if lines[j].kind == "list":
                picks = group(j)
                break
    if not 2 <= len(picks) <= 8 or any(_is_question(lines[j].mask) for j in picks):
        return [], [], set()
    texts = [tidy(LIST.sub("", lines[j].raw), 200) for j in picks]
    labels = [(m.group(1) if (m := LABEL.match(lines[j].raw)) else "") for j in picks]
    return texts, labels, set(picks)


def find(text: str) -> list[Found]:
    lines = _lines(text)
    if not lines:
        return []
    last = lines[-1].block
    out: list[Found] = []
    used: set[int] = set()
    flat = [(i, raw, mask) for i, ln in enumerate(lines) for raw, mask in _sentences(ln)]
    group = ""  # kind given to every point of a list by the line above it
    previous = -9
    for n, (i, raw, mask) in enumerate(flat):
        line = lines[i]
        if line.kind != "list":
            group = ""
        if i in used:
            continue
        after = flat[n + 1][2] if n + 1 < len(flat) else ""
        kind = _kind(mask, line, flat[n - 1][2] if n and flat[n - 1][0] == i else "", after if n + 1 < len(flat) and flat[n + 1][0] == i else "", line.block >= last - 1)
        follows = i + 1 < len(lines) and lines[i + 1].kind == "list" and line.kind != "list"
        if follows and LATER_HEAD.match(mask) and len(mask) <= 40:
            group = "later"
            continue
        if follows and (kind == "you" or not kind and YOU_HEAD.match(mask)) and mask.endswith(":"):
            group = "you"
            continue
        if follows and kind == "question" and not _is_question(mask) and _is_question(lines[i + 1].mask):
            continue  # "please answer these:" and then the questions themselves
        if kind == "question" and out and out[-1].choices and line.kind != "list" and WHICH.search(mask) and not follows:
            if raw not in out[-1].text:
                out[-1].text = tidy(out[-1].text + " " + raw)  # the choice is asked again below the list
            previous = n
            continue
        if group and line.kind == "list" and kind != "question":
            if WAIT.match(mask):
                continue
            if out and out[-1].kind == group and flat[n - 1][0] == i:
                out[-1].text = tidy(out[-1].text + " " + raw)  # one point of the list, several sentences
                continue
            kind = group
        if not kind:
            continue
        if kind == "question" and out and out[-1].kind == "question" and previous == n - 1 and flat[n - 1][0] == i:
            out[-1].text = tidy(out[-1].text + " " + raw)  # "Delete it? Or keep it?"
            previous = n
            if out[-1].choices:
                continue
            found = out[-1]
        else:
            before = [r for j, r, _ in flat[max(0, n - 2) : n] if j not in used and lines[j].kind == "para" and line.block - lines[j].block <= 2]
            found = Found(kind, tidy(raw), tidy(" ".join(before), 240))
            out.append(found)
            previous = n
        if kind == "question":
            texts, labels, picks = _choices(lines, i, mask)
            if texts:
                found.recommended = _recommended(texts, labels, lines)
                found.choices = [MARK.sub("", t) for t in texts]
                used |= picks
                out[:] = [f for f in out if f is found or f.text not in texts]
    seen, unique = set(), []
    for f in out:
        if (key := f.text.casefold()) not in seen:
            seen.add(key)
            unique.append(f)
    return unique
