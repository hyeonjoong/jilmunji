import json
import time
from pathlib import Path

import pytest

from jilmunji.find import find, hide_secrets

SETS = sorted((Path(__file__).parent.parent / "examples").glob("labelled*.jsonl"))
CASES = [json.loads(line) for f in SETS for line in f.read_text(encoding="utf-8").splitlines()]


def problems(case):
    got = find(case["text"])
    want = case["expect"]
    out = []
    if len(got) != len(want):
        out.append(f"{len(got)} items instead of {len(want)}")
    out += [f"missing {k}: {t}" for k, t in want if not any(g.kind == k and t in g.text for g in got)]
    if "choices" in case and [len(g.choices) for g in got] != [case["choices"]]:
        out.append("wrong choices")
    if "recommended" in case and [g.recommended for g in got] != [case["recommended"]]:
        out.append(f"wrong recommendation: {[g.recommended for g in got]}")
    return out


@pytest.mark.parametrize("case", [c for c in CASES if not c.get("known_miss")], ids=lambda c: c["id"])
def test_labelled(case):
    assert problems(case) == []


@pytest.mark.parametrize("text", ["\n", " ", "a", "1:2 ", "`", "\"", "- a?\n", "- a\n\nWhich?\n", "you need to: ", "Should I? ", "나중에 ", "if you want ", "1. "])
def test_hostile_text_ends_quickly(text):
    start = time.perf_counter()
    find(text * (400_000 // len(text)))
    assert time.perf_counter() - start < 5


def test_bold_marks_are_removed():
    b = "*" * 2
    (item,) = find(f"I found two ways.\n\n1. {b}Memory cache{b}: fast\n2. {b}File cache{b}: survives a restart\n\nI recommend {b}Memory cache{b}. Which one do you want?")
    assert (item.choices, item.recommended) == (["Memory cache: fast", "File cache: survives a restart"], "Memory cache: fast")


@pytest.mark.parametrize("text", ["확인 부탁드렸던 파일은 이미 받았습니다.", "고객이 확인을 부탁한 항목을 모두 반영했습니다.", "골라 주신 색으로 바꿨습니다."])
def test_a_request_in_the_past_is_not_an_item(text):
    assert find(text) == []


def test_only_secrets_are_hidden():
    for plain in ("the token expired yesterday", "token count is 1200", "https://example.com:8080/a", "the password: ask me"):
        assert hide_secrets(plain) == plain
    assert hide_secrets("postgres://u:pa55@db/x and " + "gh" + "p_" + "a1" * 15) == "postgres://u:[hidden]@db/x and [hidden]"
    assert hide_secrets("비밀번호: qwer1234!") == "비밀번호: [hidden]"


def test_a_known_miss_is_still_a_miss():
    """When a rule starts to catch one of these, its mark in the example file should go."""
    assert [c["id"] for c in CASES if c.get("known_miss") and not problems(c)] == []


TWO = "Two ways:\n\n1. Small patch\n2. Full rewrite{mark}\n\n{said} Which one do you want?"


@pytest.mark.parametrize(
    ("mark", "said", "recommended"),
    [
        (" (not recommended)", "", ""),
        (" (비추천)", "", ""),
        ("", "I don't recommend 2.", ""),
        ("", "I recommend against the full rewrite.", ""),
        ("", "2번은 추천하지 않습니다.", ""),
        ("", "I recommend 2, not 1.", "Full rewrite"),
        (" (recommended)", "", "Full rewrite"),
    ],
)
def test_a_choice_advised_against_is_not_recommended(mark, said, recommended):
    (item,) = find(TWO.format(mark=mark, said=said))
    assert item.recommended == recommended


@pytest.mark.parametrize(("said", "recommended"), [("I recommend a short test first.", ""), ("I recommend a.", "Keep it"), ("I recommend a because it is safe.", "Keep it")])
def test_the_word_a_is_not_choice_a(said, recommended):
    (small,) = find(f"a) Keep it\nb) Drop it\n\n{said} Which one do you want?")
    assert small.recommended == recommended


def test_a_question_after_code_is_found():
    code = "x = 1\n" * 4000
    for before in (f"Intro.\n```\n{code}```", "````\n```\ncode\n````", "```pip install x```"):
        assert [(f.kind, f.text) for f in find(f"{before}\n\nShould I deploy it?")] == [("question", "Should I deploy it?")]
    assert find("```python\n# Should I deploy it?\n```\nDone.") == []


@pytest.mark.parametrize("text", ["Nothing needs your approval.", "There is nothing you need to do.", "Nothing was left for later.", "보류한 항목은 없습니다."])
def test_nothing_to_do_is_not_an_item(text):
    assert find(text) == []
