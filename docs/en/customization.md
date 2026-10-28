# Adopting the template

[简体中文](../zh-CN/customization.md)

1. Define your task types and checkable outputs. Keep domain requirements in task
   inputs/configuration rather than making one business's rules global.
2. Choose one documentation/manual language per session. Field names and stable
   identities remain the same across languages.
3. Set the manager's routing scope, the owner's acceptance authority, and the
   human decisions that need escalation. Preserve one owner for each decision.
4. Select tools/runtimes per role. A role should not depend on a model brand.
   Define shared screens/phones as resources, with exact execution boundaries.
5. Configure communication audiences, voice examples, and sending permissions.
   Adapt style to the user; shortness or missing punctuation is not universal.
6. Implement one external adapter at a time and validate its behavior using
   fictional tasks before real actions.

## What to customize where

| Change | Location |
|---|---|
| Who decides and how roles work | `AGENTS.md`, role manuals |
| Channel destinations, resource IDs, model/account references | Adapter configuration |
| One task's objective, requirements, inputs and acceptance | Durable task records |
| Reusable execution/review technique | `methods/` or your chosen skill system |
| User voice and relevant human examples | Voice profile and private sample library |
| Failure evidence and recovery notes | Runtime records, not appended global prohibitions |

## Methods and learning

The [review method](../../methods/en/task-review.md) helps an existing owner inspect
work. The [retrospective method](../../methods/en/retrospective.md) helps the existing
manager collect evidence and propose scoped lessons. Neither introduces another
approval authority. If your runtime uses skills, package these methods in its
native format and load them only for relevant work.

Keep lesson source, applicability, status, revision, and retirement criteria. A
tool finding is a clue; actual evidence and the current task decide what applies.
Automatic collection may gather evidence, but the responsible agent decides the
lesson and whether to change a manual.

## First integration acceptance

Complete one fictional task end to end, including new input, a saved revision,
one interrupted run, owner review, authorization, sending, and receiver evidence.
Demonstrate that a repeated event or an old human answer cannot create new work.
Record which exact runtime/channel/device environment you tested.
