# Changelog

## 0.1.1 (2026-12-30)

Wrong results that were fixed:

- A choice the agent advised against ("not recommended", "I don't recommend 2", "추천하지 않습니다") was shown as recommended by the agent. "I recommend a short test" also marked choice A.
- A refusal in which you wrote what to do instead stayed on the sheet as a refused permission, although you had answered. The same happened to a question tool call refused with words, and to an answered one whose text said "timed out" or similar.
- The question at the end of a message was lost after a code block that began before the last 20,000 characters, a code block inside another one, or a line that starts and ends with three backticks.
- "Nothing needs your approval", "nothing you need to do" and "보류한 항목은 없습니다" were listed as waiting.
- More wordings are found, such as "I need you to pick", "what you'd like to do", "once you've added it", "can wait until", "맞는지 모르겠습니다" and "해도 된다고 하시면".
- After a new sheet, `done 1 --undo` could not bring back an item that was marked done, or said it had brought back another one. `jilmunji done` now lists the done items with ids that do not change, and `jilmunji done ID --undo` takes such an id.
- The sample in the README did not match its command.
- `jilmunji | head` no longer ends with a broken pipe message.

A fifth labelled set of 20 messages was added, with its result before these fixes in the README.

## 0.1.0 (2026-12-30)

- Sheet of open questions, refused permissions, things only the person can do, postponed steps and offers from local Claude Code transcripts, in English and Korean.
- Settled by a reply, a copy of the session, a later session in the same folder, or files.
- The number of earlier questions that count as answered because of a later message, and `--replied` to list them.
- `done`, `answer`, `forget`, `--settled`, and output as text, Markdown, HTML and JSON.
