import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jilmunji import cli
from jilmunji.settle import Item
from jilmunji.sheet import age, back

NOW = time.time()
HOUR = 3600


class World:
    """Invented transcripts in a temporary folder."""

    def __init__(self, tmp: Path):
        self.projects = tmp / "projects"
        self.work = tmp / "shop"
        self.work.mkdir()
        self.n = 0

    def session(self, sid, *records, folder=None, title=None, entry="cli", mtime=None):
        folder = str(folder or self.work)
        lines = [{"type": "custom-title", "customTitle": title, "sessionId": sid}] if title else []
        for r in records:
            self.n += 1
            if r["type"] == "assistant" and not r["message"]["id"]:
                r["message"]["id"] = f"msg{self.n}"
            lines.append({"uuid": f"u{self.n}", "sessionId": sid, "cwd": folder, "entrypoint": entry, "isSidechain": False} | r)
        d = self.projects / "p"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{sid}.jsonl"
        f.write_text("".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in lines), encoding="utf-8")
        if mtime:
            os.utime(f, (mtime, mtime))
        return f


def at(hours):
    return datetime.fromtimestamp(NOW - hours * HOUR, UTC).isoformat().replace("+00:00", "Z")


def me(hours, text, **more):
    return {"type": "user", "timestamp": at(hours), "message": {"role": "user", "content": text}} | more


def agent(hours, text, mid=None):
    return {"type": "assistant", "timestamp": at(hours), "message": {"id": mid, "role": "assistant", "content": [{"type": "text", "text": text}]}}


def call(hours, tool, tool_input, cid="t1"):
    return {"type": "assistant", "timestamp": at(hours), "message": {"id": None, "role": "assistant", "content": [{"type": "tool_use", "id": cid, "name": tool, "input": tool_input}]}}


def result(hours, text, cid="t1", error=False, **more):
    return {"type": "user", "timestamp": at(hours), "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": cid, "content": text, "is_error": error}]}} | more


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("JILMUNJI_HOME", str(tmp_path / "state"))
    monkeypatch.chdir(tmp_path)
    return World(tmp_path)


def run(world, capsys, *args):
    code = cli.main(["--projects", str(world.projects), *args])
    got = capsys.readouterr()
    assert code == 0, got.err
    return got.out


def data(world, capsys, *args):
    return json.loads(run(world, capsys, "--json", "--settled", *args))


def texts(d):
    return [i["text"] for i in d["items"]]


ASK = "Should I delete the old loader in legacy/load.py, or keep it?"


def test_the_whole_sheet_as_text(world, capsys):
    world.session("aaa", me(50, "clean up the importer"), agent(49, "Tests pass.\n\nWhich store do you want?\n\n1. SQLite (recommended)\n2. Postgres"), title="Importer")
    world.session("bbb", me(6, "mail"), agent(5, "The mailer is ready. You need to add the key to `.env`. I left the retry for later. Let me know if you want a test."), title="Mailer")
    world.session("ccc", me(3, "x"), agent(2, "Done. All good."))
    out = run(world, capsys)
    assert out.startswith("1 waiting for an answer, 1 only you can do, 1 left for later, 1 offers\nlast 7 days: 3 sessions read, 0 automated runs left out, 0 settled, 0 marked done\n")
    where = f"cd {world.work} && claude --resume aaa" if os.name != "nt" else f"claude --resume aaa   (in the folder {world.work})"
    assert f"""Waiting for your answer

  1. shop / Importer, 2 days
     Which store do you want?
     before it: Tests pass.
       1) SQLite (recommended by the agent)
       2) Postgres
     {where}
""" in out
    order = [out.index(s) for s in ("Only you can do these", "  2. shop / Mailer, 5 hours", "Left for later by the agent", "  3. shop / Mailer", "Offers, no answer needed", "  4. shop / Mailer")]
    assert order == sorted(order)


def test_a_reply_settles_and_a_notification_does_not(world, capsys):
    world.session("a", me(9, "go"), agent(8, ASK), me(7, "keep it"), agent(6, "Kept."))
    world.session("b", me(9, "go"), agent(8, ASK), me(7, "<task-notification>job done</task-notification>", turnOrigin="task_notification"), agent(6, "The background job ended."))
    world.session("c", me(9, "go"), agent(8, ASK), me(7, "<command-name>/compact</command-name>"))
    d = data(world, capsys)
    assert [(i["session"], i["age_hours"]) for i in d["items"]] == [("b", 8.0), ("c", 8.0)]


def test_a_message_typed_while_the_agent_works_is_a_reply(world, capsys):
    queued = {"type": "attachment", "timestamp": at(7), "attachment": {"type": "queued_command", "commandMode": "prompt", "prompt": "keep it"}}
    world.session("a", me(9, "go"), agent(8, ASK), queued)
    assert data(world, capsys)["items"] == []


def test_text_before_a_tool_call_is_not_the_end_of_a_turn(world, capsys):
    world.session("a", me(9, "go"), agent(8, ASK), call(8, "Bash", {"command": "ls"}), result(8, "ok"), agent(7, "I kept it."))
    assert data(world, capsys)["items"] == []


QUESTION = {"questions": [{"question": "Which plan?", "header": "Plan", "multiSelect": False, "options": [{"label": "Small (Recommended)", "description": "x"}, {"label": "Large", "description": "y"}]}]}


def test_question_tool(world, capsys):
    world.session("open", me(9, "go"), call(8, "AskUserQuestion", QUESTION))
    world.session("dismissed", me(9, "go"), call(7, "AskUserQuestion", QUESTION), result(7, "The user doesn't want to proceed with this tool use.", error=True), me(7, "[Request interrupted by user for tool use]"))
    world.session("answered", me(9, "go"), call(8, "AskUserQuestion", QUESTION), result(8, "Your questions have been answered: Small"), agent(7, "Done."))
    world.session("broken", me(9, "go"), call(6, "AskUserQuestion", {"questions": "x"}))
    d = data(world, capsys)
    assert [i["session"] for i in d["items"]] == ["open", "dismissed", "broken"]
    assert (d["items"][0]["choices"], d["items"][0]["recommended"]) == (["Small", "Large"], "Small")


def test_refused_permission(world, capsys):
    no = "Permission to use Bash has been denied."
    push = {"command": "git push origin main"}
    world.session("stuck", me(9, "go"), call(8, "Bash", push), result(8, no, error=True), agent(7, "The push was blocked."))
    world.session("worked", me(9, "go"), call(8, "Bash", push), result(8, no, error=True), call(8, "Bash", push, "t2"), result(8, "ok", "t2"), agent(7, "It was refused at first."))
    world.session("around", me(9, "go"), call(8, "Bash", push), result(8, no, error=True), agent(7, "All finished."))
    world.session("failed", me(9, "go"), call(8, "Bash", push), result(8, "exit code 1", error=True), agent(7, "I could not push."))
    d = data(world, capsys)
    assert [(i["session"], i["kind"], i["text"]) for i in d["items"]] == [("stuck", "permission", "Bash was refused: git push origin main")]
    assert d["items"][0]["context"] == "The push was blocked."


def test_automated_runs_are_left_out(world, capsys):
    world.session("sdk", me(9, "go"), agent(8, ASK), entry="sdk-cli")
    world.session("child", me(9, "go", entrypointInherited=True, turnOrigin="sdk"), agent(8, ASK))
    world.session("cron", me(9, "<scheduled-task name='x'>go</scheduled-task>", turnOrigin="scheduled"), agent(8, ASK))
    world.session("taken-over", me(9, "go", turnOrigin="sdk"), me(8.5, "hello", turnOrigin="human"), agent(8, ASK))
    d = data(world, capsys)
    assert [i["session"] for i in d["items"]] == ["taken-over"]
    assert (d["sessions_read"], d["automated_left_out"]) == (1, 3)


def test_later_session_in_the_same_folder(world, capsys):
    world.session("a", me(9, "go"), agent(8, ASK))
    world.session("same", me(5, "delete the old loader in legacy/load.py please"), agent(5, "Done."))
    d = data(world, capsys)
    assert d["items"] == []
    assert [i["settled"] for i in d["settled"]] == ["taken up in a later session in the same folder"]


def test_other_folder_or_other_subject_settles_nothing(world, capsys, tmp_path):
    world.session("a", me(9, "go"), agent(8, ASK))
    world.session("same", me(5, "change the colour of the header"), agent(5, "Done."))
    world.session("other", me(5, "delete the old loader in legacy/load.py please"), agent(5, "Done."), folder=tmp_path / "elsewhere")
    world.session("before", me(20, "delete the old loader in legacy/load.py please"), agent(19, "Done."))
    assert texts(data(world, capsys)) == [ASK]


def test_copies_of_a_session(world, capsys):
    world.session("a1", me(9, "go"), agent(8, ASK, "m1"))
    world.session("a2", me(9, "go"), agent(8, ASK, "m1"), me(7, "keep it"), agent(6, "Kept."))
    world.session("b1", me(9, "go"), agent(8, "Shall I go ahead?", "m2"))
    world.session("b2", me(9, "go"), agent(8, "Shall I go ahead?", "m2"), me(7, "<task-notification>x"), agent(6, "Job ended."))
    d = data(world, capsys)
    assert [i["session"] for i in d["items"]] == ["b2"]
    assert sorted(i["settled"] for i in d["settled"]) == ["answered in a copy of this session", "listed under a newer copy of this session"]


def test_files_settle(world, capsys):
    (world.work / "legacy").mkdir()
    (world.work / "kept.py").write_text("x", encoding="utf-8")
    env = world.work / ".env"
    env.write_text("K=1", encoding="utf-8")
    old = world.work / "old.toml"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (NOW - 20 * HOUR,) * 2)
    logs = world.work / ".git" / "logs"
    logs.mkdir(parents=True)
    (logs / "HEAD").write_text(f"0 1 A <a@example.com> {int(NOW - HOUR)} +0900\tcommit: x\n", encoding="utf-8")
    world.session("gone", me(9, "go"), agent(8, ASK))
    world.session("kept", me(9, "go"), agent(8, "Should I delete `kept.py`?"))
    world.session("bare", me(9, "go"), agent(8, "Should I delete `load.py`?"))
    world.session("env", me(9, "go"), agent(8, "You need to add the key to `.env`."))
    world.session("old", me(9, "go"), agent(8, "You need to add the key to `old.toml`."))
    world.session("commit", me(9, "go"), agent(8, "Should I commit this?"))
    world.session("push", me(9, "go"), agent(8, "Should I commit and push this?"))
    d = data(world, capsys)
    assert {i["session"]: i["settled"] for i in d["settled"]} == {"gone": "the file is gone", "env": "the file was changed since", "commit": "committed since"}
    assert {i["session"] for i in d["items"]} == {"kept", "bare", "old", "push"}


def test_an_unanswered_question_before_a_reply_is_counted_and_can_be_listed(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Should I use blue?\n\nShould I delete the backups?"), me(7, "blue"), agent(6, "It is blue."))
    copy = [me(30, "go"), agent(29, "Shall I go ahead?", "m1"), me(28, "yes"), agent(27, "Done.", "m2")]
    world.session("b1", *copy)
    world.session("b2", *copy)
    world.session("answered", me(9, "go"), call(8, "AskUserQuestion", QUESTION), result(8, "Your questions have been answered: Small"), agent(7, "Done."))
    out = run(world, capsys)
    assert "\n3 earlier questions and requests count as answered only because you wrote later in the same session (--replied lists them)\n" in out
    assert "delete the backups" not in out
    listed = run(world, capsys, "--replied")
    assert "  - shop / go: Should I delete the backups? (you wrote next: blue)\n" in listed
    assert "Should I delete the backups?" in run(world, capsys, "--replied", "--md") and "Should I delete the backups?" in run(world, capsys, "--replied", "--html")
    d = data(world, capsys, "--replied")
    assert (d["replied_count"], [i["text"] for i in d["replied"]]) == (3, ["Shall I go ahead?", "Should I use blue?", "Should I delete the backups?"])


def test_one_earlier_question_reads_well(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"), me(7, "blue"), agent(6, "It is blue."))
    assert "\n1 earlier question or request counts as answered only" in run(world, capsys)


def test_secrets_are_hidden_on_the_sheet_and_in_the_state_file(world, capsys):
    key = "sk-" + "ant-api03-" + "Ab1" * 12
    world.session("a", me(9, f"use {key}"), agent(8, f"Should I write {key} or DB_PASSWORD=hunter2hunter2 to the file?"))
    push = {"command": "curl -H 'Authorization: Bearer abc123def456' https://e.example"}
    world.session("b", me(9, "go"), call(8, "Bash", push), result(8, "Permission to use Bash has been denied.", error=True), agent(7, "It was blocked."))
    seen = run(world, capsys) + run(world, capsys, "--json") + run(world, capsys, "--html") + cli.state_file().read_text(encoding="utf-8")
    assert "Should I write [hidden] or DB_PASSWORD=[hidden] to the file?" in seen
    assert not any(s in seen for s in ("Ab1Ab1", "hunter2", "abc123def456"))


def test_the_state_file_is_private_and_can_be_deleted(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    run(world, capsys)
    f = cli.state_file()
    if os.name != "nt":
        assert (f.stat().st_mode & 0o777, f.parent.stat().st_mode & 0o777) == (0o600, 0o700)
    assert [x.name for x in f.parent.iterdir()] == ["state.json"]
    assert cli.main(["forget"]) == 0
    assert "Deleted" in capsys.readouterr().out and not f.exists()
    assert cli.main(["forget"]) == 0
    assert "Nothing is stored" in capsys.readouterr().out


def test_the_sheet_is_printed_even_if_it_cannot_be_stored(world, capsys, monkeypatch):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))

    def fail(state):
        raise PermissionError("read-only")

    monkeypatch.setattr(cli, "save_state", fail)
    assert cli.main(["--projects", str(world.projects)]) == 0
    got = capsys.readouterr()
    assert "Shall I go ahead?" in got.out and "could not be stored" in got.err


def test_a_done_mark_set_during_a_long_read_is_kept(world, capsys, monkeypatch):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    run(world, capsys)
    read = cli.read_all

    def slow(*args):
        got = read(*args)
        cli.main(["done", "1"])  # another window, while this one still reads
        return got

    monkeypatch.setattr(cli, "read_all", slow)
    run(world, capsys)
    assert len(cli.load_state()["done"]) == 1


@pytest.mark.skipif(os.name == "nt", reason="the printed command is for a POSIX shell")
def test_the_printed_command_is_safe_in_a_shell(tmp_path):
    folder = tmp_path / "a'; touch planted; $(touch planted) `touch planted`"
    folder.mkdir()
    item = Item("question", "x", 0, "abc", "n", "p", str(folder))
    out = subprocess.run(["sh", "-c", back(item).replace("claude --resume", "pwd; echo")], capture_output=True, text=True, cwd=tmp_path, check=True).stdout
    assert out == f"{folder.resolve()}\nabc\n"
    assert not list(tmp_path.rglob("planted"))
    assert back(Item("question", "x", 0, "abc", "n", "p", "/a\nb")) == "claude --resume abc"


def test_a_file_name_cannot_become_an_option_of_the_command(world, capsys):
    world.session("--dangerously-skip-permissions", me(9, "go"), agent(8, "Shall I go ahead?"))
    assert "dangerously" not in run(world, capsys)


def test_a_folder_name_too_long_does_not_stop_it(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I delete `a/b.py`?"), folder="/" + "y" * 5000)
    assert texts(data(world, capsys)) == ["Shall I delete `a/b.py`?"]


def test_period(world, capsys):
    old = 24 * 10
    world.session("old", me(old + 1, "go"), agent(old, "Shall I go ahead?"), mtime=NOW - old * HOUR)
    world.session("touched", me(old + 1, "go"), agent(old, "Shall I continue?"))
    d = data(world, capsys)
    assert (texts(d), d["sessions_read"]) == ([], 0)
    assert texts(data(world, capsys, "--all")) == ["Shall I go ahead?", "Shall I continue?"]
    assert "10 days" in run(world, capsys, "--days", "11")


def test_done_uses_the_numbers_of_the_last_sheet(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    world.session("b", me(9, "go"), agent(7, "Shall I continue?"))
    run(world, capsys)
    assert cli.main(["done", "2"]) == 0
    assert capsys.readouterr().out == "Done: Shall I continue?\n"
    assert texts(data(world, capsys)) == ["Shall I go ahead?"]
    assert cli.main(["done", "2"]) == 1
    assert "no item 2 on the last sheet, which has 1" in capsys.readouterr().err
    key = data(world, capsys)["items"][0]["id"]
    assert cli.main(["done", key]) == 0
    assert "2 marked done" in run(world, capsys)
    assert run(world, capsys, "done", key, "--undo") == "Back on the sheet: Shall I go ahead?\n"  # an id works after a new sheet too
    assert texts(data(world, capsys)) == ["Shall I go ahead?"]


def test_done_undo(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    run(world, capsys)
    cli.main(["done", "1"])
    cli.main(["done", "1", "--undo"])
    capsys.readouterr()
    assert texts(data(world, capsys)) == ["Shall I go ahead?"]


def test_answer_writes_one_block_per_session(world, capsys, monkeypatch):
    world.session("a", me(9, "go"), agent(8, "Which store do you want?\n\n1. SQLite\n2. Postgres"), title="Importer")
    world.session("b", me(9, "go"), agent(7, "Shall I continue?"))
    world.session("c", me(9, "go"), agent(6, "Want me to add a test?"))
    replies = iter(["2", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(replies))
    run(world, capsys, "answer", "-o", "a.md")
    text = Path("a.md").read_text(encoding="utf-8")
    assert "## shop / Importer" in text and "claude --resume a" in text
    assert "```text\nYou asked: Which store do you want?\nMy answer: Postgres\n```\n" in text
    assert "Shall I" not in text and "Want me" not in text
    assert cli.main(["--projects", str(world.projects), "answer", "-o", "a.md"]) == 1
    assert "already exists and was not changed" in capsys.readouterr().err


def test_outputs_escape_what_a_session_says(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Should I keep <script>alert(1)</script> and [x](http://e.example)\x1b[31m?"), title="<b>T</b>")
    page = run(world, capsys, "--html")
    assert "<script" not in page and "&lt;script&gt;alert(1)" in page and "&lt;b&gt;T" in page and "http-equiv" not in page
    assert not re.search(r"(?:src|href)=", page)
    md = run(world, capsys, "--md")
    assert "\\<script\\>" in md and "\\[x\\]" in md
    assert "\x1b" not in run(world, capsys)


def test_output_never_overwrites(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    Path("s.md").write_text("mine", encoding="utf-8")
    assert cli.main(["--projects", str(world.projects), "--md", "-o", "s.md"]) == 1
    assert Path("s.md").read_text(encoding="utf-8") == "mine"


def test_strange_files_do_not_stop_it(world, capsys):
    world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    d = world.projects / "p"
    (d / "x.jsonl").write_bytes(b'\xff\xfe{"type":"user"\n[]\n"user"\n{"type":"user","message":3}\n{"type":"assistant","message":{"content":[3,{"type":"tool_use"}]}}\n{"type":"user","message":{"content":[{"type":"tool_result"}]}}\n')
    (d / "bad name;rm.jsonl").write_text("{}", encoding="utf-8")
    assert texts(data(world, capsys)) == ["Shall I go ahead?"]


def test_messages(world, capsys, tmp_path):
    assert cli.main(["--projects", str(tmp_path / "none")]) == 1
    assert "is not a folder" in capsys.readouterr().err
    f = cli.state_file()
    f.parent.mkdir(parents=True)
    f.write_text("{", encoding="utf-8")
    assert cli.main(["done", "1"]) == 1
    assert "cannot be read" in capsys.readouterr().err
    assert f.read_text(encoding="utf-8") == "{"


def test_transcripts_are_not_changed(world, capsys):
    f = world.session("a", me(9, "go"), agent(8, "Shall I go ahead?"))
    before = (f.read_bytes(), f.stat().st_mtime_ns)
    run(world, capsys)
    assert (f.read_bytes(), f.stat().st_mtime_ns) == before


@pytest.mark.parametrize("seconds, text", [(-5, "0 min"), (59 * 60, "59 min"), (3600, "1 hour"), (86399, "23 hours"), (86400, "1 day"), (3 * 86400, "3 days")])
def test_age(seconds, text):
    assert age(seconds) == text


REFUSAL = "The user doesn't want to proceed with this tool use. The tool use was rejected. To tell you how to proceed, the user said:\n"


def test_a_refusal_with_words_is_an_answer(world, capsys):
    world.session("s1", me(5, "install it"), call(4, "Bash", {"command": "npm install x"}), result(3, REFUSAL + "use pnpm", error=True), agent(2, "Installed with pnpm."))
    ask = {"questions": [{"question": "Retry the upload?", "options": [{"label": "Yes"}, {"label": "No (not recommended)"}]}]}
    world.session("s2", me(5, "go"), call(4, "AskUserQuestion", ask), result(3, REFUSAL + "skip it", error=True), agent(2, "Skipped."))
    assert data(world, capsys)["items"] == []
    world.session("s3", me(5, "go"), call(4, "Bash", {"command": "rm x"}), result(3, REFUSAL, error=True))
    world.session("s4", me(5, "go"), call(4, "AskUserQuestion", ask))
    got = data(world, capsys)["items"]
    assert [(i["text"], i["recommended"]) for i in got] == [("Retry the upload?", None), ("Bash was refused: rm x", None)]


def test_an_answered_tool_question_about_a_timeout_is_settled(world, capsys):
    ask = {"questions": [{"question": "The upload timed out. Retry?"}]}
    world.session("s1", me(5, "go"), call(4, "AskUserQuestion", ask), result(3, 'User has answered your questions: "The upload timed out. Retry?"="Yes".'), agent(2, "Uploaded."))
    assert data(world, capsys)["items"] == []


@pytest.mark.skipif(os.name == "nt", reason="Windows reports a closed pipe in another way")
def test_a_closed_pipe_is_quiet(world):
    for n in range(300):
        world.session(f"s{n}", me(5, "go"), agent(4, f"Done.\n\nShould I deploy build number {n} to the staging server now?"))
    p = subprocess.Popen([sys.executable, "-m", "jilmunji", "--projects", str(world.projects)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdout.readline()
    p.stdout.close()
    err = p.stderr.read()
    p.stderr.close()
    assert (p.wait(timeout=30), err) == (0, b"")


def test_done_can_be_undone_after_a_new_sheet(world, capsys):
    world.session("s1", me(5, "go"), agent(4, "Should I deploy it?"))
    world.session("s2", me(5, "go"), agent(3, "Should I delete the old table?"))
    run(world, capsys)
    run(world, capsys, "done", "1", "2")
    assert data(world, capsys)["items"] == []
    assert cli.main(["done", "1", "--undo"]) == 1
    assert "Run jilmunji done to list the done items" in capsys.readouterr().err
    listed = run(world, capsys, "done").splitlines()
    assert [x.split("  ", 1)[1] for x in listed[:2]] == ["Should I deploy it?", "Should I delete the old table?"]
    key = listed[1].split()[0]
    assert run(world, capsys, "done", key, "--undo") == "Back on the sheet: Should I delete the old table?\n"
    assert texts(data(world, capsys)) == ["Should I delete the old table?"]
    # Number 1 is now an item that is not done: it must not be reported as brought back.
    assert cli.main(["done", "1", "--undo"]) == 1
    capsys.readouterr()


def test_done_marks_of_the_first_version_still_work(world, capsys):
    world.session("s1", me(5, "go"), agent(4, "Should I deploy it?"))
    key = data(world, capsys)["items"][0]["id"]
    cli.save_state({"done": {key: 1767000000}, "last": []})
    assert data(world, capsys)["items"] == []
    assert run(world, capsys, "done").startswith(f"{key}  (marked by version 0.1.0")
    run(world, capsys, "done", key, "--undo")
    assert texts(data(world, capsys)) == ["Should I deploy it?"]
