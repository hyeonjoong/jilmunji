# jilmunji

One sheet of every question your Claude Code sessions still wait on.

People run many agent sessions, and most end by asking something or waiting for a decision. A day later nobody remembers which ones still wait, and the work stands still. The questions are worth answering: in a study of coding agents given vague tasks, letting the agent ask and get an answer improved results by up to 74% over working without interaction ([arXiv 2502.13069](https://arxiv.org/abs/2502.13069)). That study does not measure how often questions go unanswered, and we found no study that does.

A jilmunji is a question sheet in Korean. This one reads the transcripts Claude Code already keeps on your computer. It needs no hook, makes no model call and sends nothing anywhere.

[한국어 안내](https://github.com/hyeonjoong/jilmunji/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/jilmunji/blob/main/docs/planning.ko.md)

```
2 waiting for an answer, 1 only you can do, 1 left for later, 1 offers
all time: 4 sessions read, 1 automated runs left out, 0 settled, 0 marked done
1 earlier question or request counts as answered only because you wrote later in the same session (--replied lists them)

Waiting for your answer

  1. shop / Importer clean-up, 2 days
     Which store do you want?
     before it: The import works and all 14 tests pass. The sessions need a place to live.
       1) SQLite, one file, no server (recommended by the agent)
       2) Postgres, needs a server
     cd /work/shop && claude --resume 11111111-aaaa-4aaa-8aaa-000000000001

  2. shop / Release, 4 hours
     Bash was refused: git push origin main
     before it: The notes are written. The push was not allowed, so the release is not out.
     cd /work/shop && claude --resume 33333333-cccc-4ccc-8ccc-000000000003

Only you can do these

  3. shop / Order mails, 1 day
     You need to add the key to `mail.env` before it can send.
     ...
```

This is the output for the invented transcripts in `examples/projects`, cut after the third item. From a clone: `jilmunji --all --projects examples/projects`. The ages depend on the day you run it.

## Start

```bash
pip install git+https://github.com/hyeonjoong/jilmunji
```

```bash
jilmunji
```

| command | does |
|---|---|
| `jilmunji` | the sheet for today and the last 7 days |
| `jilmunji --all`, `--days 30` | a longer period |
| `jilmunji done 2 5` | takes items off, by the numbers of the last sheet. `--undo` puts them back |
| `jilmunji done` | lists the done items with their ids. After a new sheet the numbers have changed, so use the id: `jilmunji done ID --undo` |
| `jilmunji answer` | goes through the items one by one and writes a new Markdown file with your answers per session, ready to paste |
| `jilmunji --settled` | also lists what was left out as settled, with the reason |
| `jilmunji --replied` | also lists earlier questions that count as answered only because you wrote later in the same session |
| `jilmunji forget` | deletes the stored sheet and all done marks |
| `--json`, `--md`, `--html`, `-o FILE` | other forms. An existing file is never overwritten |

The command to go back to a session is printed and never run.

## What is on the sheet

1. Waiting for your answer: questions and choices at the end of a turn, a question tool call that was never answered, and a refused permission when you refused it without a word or the agent's last message says something was blocked.
2. Only you can do these: "you need to add the key", "please log in".
3. Left for later by the agent: "I left the retry for later".
4. Offers: "let me know if you want a test". They need no answer and come last.

Within each part the longest wait comes first.

## What counts as settled

- You wrote anything later in the same session. The tool does not check whether you answered that very question: if the agent asked two things and you answered one, the other leaves the sheet too. The top of the sheet says how many earlier questions and requests went this way, and `--replied` lists them with the start of what you wrote next. That list includes the ones you did answer. Commands such as `/compact` and messages from background jobs are not replies. A refusal in which you wrote what to do instead is one.
- You answered in a resumed or forked copy of the session. Without an answer, only the newest copy is listed.
- A later session in the same folder has a message from you with at least three of the question's telling words and at least 60% of them.
- The files show it: a file you were asked about deleting is gone, a file you were asked to fill in was changed since, or git's own log has a later commit or push.

Rhetorical questions ("Why did it fail? Because..."), headings, quoted text and code are skipped. Runs started by a program (`claude -p`, the SDK, scheduled tasks) are left out and counted.

## What was tested

Finding questions is pattern matching on English and Korean sentences. The five labelled sets are in `examples/`. First runs, before any fix:

| set | messages entirely right |
|---|---|
| 40 invented messages, known while the rules were written | 40 of 40 |
| 24 harder invented messages, written after the rules | 13 of 24 |
| 12 closing messages written by Claude Haiku for given situations | 6 of 12 |
| 25 invented messages, 13 Korean and 12 English, written by a reviewing agent before it read the rules | 18 of 25 |
| 20 invented messages, half Korean, written by another agent after 0.1.0, when it had read the README but not the rules | 12 of 20 |

All rows but the first are the ones to believe. In the review set 11 of the 17 waiting questions were found, one more was filed as an offer, and one extra line was listed. 10 of the 25 messages hold no question, which is the easier part. In the last set 5 of the 10 waiting messages were found, and the four questions of a survey the agent had written were listed as if they were for you. After fixes the sets pass except for four messages marked as known misses, but that only shows the rules now fit these texts. On a new message expect something like the first runs: for the Haiku messages the main point was right in 9 of 12, and most other errors were extra or misfiled lines.

The rest of the tests check the printed sheet, ages, every settling rule, escaping, hidden secrets, that the printed command is safe in a shell, and that transcripts stay unchanged.

## Similar tools

- [Agent view](https://code.claude.com/docs/en/agent-view) in Claude Code (`claude agents`) shows the question of each background session and lets you reply there. Interactive sessions in other terminals do not appear until you send them to the background. If all your sessions run there, use it instead.
- [Inbox](https://github.com/petekp/inbox/wiki) is a plugin that keeps questions and tasks per conversation. It understands more than patterns can, and normally makes two extra model calls after each reply.
- [Waiting](https://github.com/silas/waiting) is a macOS menu bar app that shows which running sessions need you.

jilmunji looks back instead: it covers sessions that ended before it was installed, and costs nothing per reply.

## Limits

- It misses questions in unusual words and lists some lines that need nothing from you. Only English and Korean are read.
- A permission prompt that was still open when the session was closed leaves no trace that can be told from a crash, so it is not listed.
- Claude Code deletes old transcripts after a while. What is gone cannot be listed.
- `--all` reads every transcript and can take from seconds to a minute.
- The transcript format is not documented and may change.
- `~/.jilmunji/state.json` holds your done marks with their text and the text of the last sheet, which may be private. On Linux and macOS only your account can read it. `jilmunji forget` deletes it and `JILMUNJI_HOME` moves it.
- Keys, tokens and passwords of common shapes are shown as `[hidden]` everywhere. Others are not recognised, so read a sheet before you share it.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n 2
```

No dependencies. MIT license.
