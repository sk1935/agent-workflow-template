# Speaking plainly

[简体中文](../zh-CN/communication.md)

Clear communication is part of workflow design. Use the shared
[communication manual](../../agents/en/communication.md) in each speaking role.
The [voice profile](../../config/voice.example.toml) is an integration example;
the local CLI does not load it.

## What reaches the agent

Provide the current question prominently, followed by relevant current facts and
new information from other roles. Label older information and resolved questions.
Long operational histories and the agent's own old replies can cause repetition
and stale answers. Retrieve what the current decision needs.

Status producers should return an accurate observation: arranged, started, saved,
accepted, send attempted, or confirmed at the recipient. A misleading tool result
cannot reliably be repaired by asking the agent to use friendlier wording.

## What reaches the person

Use an explicit final-reply outlet. A working note, tool log, or narration of an
investigation is not automatically a final reply. Transport may format text and
redact credentials while preserving meaning. The speaking role chooses wording;
regular expressions do not infer approval or rewrite its business conclusion.

| Situation | Example response |
|---|---|
| Request queued; worker has not started | "It is arranged and has not started yet." |
| Send clicked; no receiver evidence | "Send was clicked. I have not confirmed it arrived yet." |
| One missing input | "Please send the original dataset." |
| Recipient needs opening steps | "Extract the zip, then open index.html in your browser." |

Answer the question first, with detail proportional to the action. A short reply
is not always enough, and a friendly filler is not always needed. State real
uncertainty. Avoid unasked process reports and repeated reassurance.

## Audience and voice

The operator needs outcomes and decisions. External collaborators need an answer
and enough context to identify the task or file. Internal agents need exact
requirements, versions, evidence, and paths. These can be different messages.

Retrieve relevant human-written samples together with the messages they answered.
Tag sample origin: human original, AI draft, AI sent, or adopted suggestion. Keep
private sample libraries local. Do not train the next reply on the system's own
messages mislabeled as the user's natural voice. The repository contains only
[fictional bilingual cases](../../examples/communication/cases.json).

## When to speak and how to review

Reply when someone awaits an answer, input must be requested, an outcome is ready,
or a change affects their plan. Routine retries can stay in the record. Update an
existing notice when it is the same issue and the channel supports editing.

Human review asks: did it answer the current question, preserve facts and
uncertainty, give a clear action when needed, fit the audience, and avoid needless
repeat messages? Track clarification requests, duplicate notifications, incorrect
claims of success, and edited/adopted suggestions. These are observations, not
automatic stylistic vetoes. No additional rewriting agent is required.
