# Generalized design lessons

[简体中文](../zh-CN/design-lessons.md)

These lessons explain architecture choices without importing private incidents or
domain-specific policies.

| Failure pattern | Structural response |
|---|---|
| Several components disagree on whether work is acceptable | Give acceptance to one task owner; tools report findings |
| Conversation ends and its subprocess disappears | Persist requests and execute outside that chat turn |
| Model says complete but actual work differs | Review actual output; retain run and file evidence |
| Every fix adds a new gate | Inspect the role's inputs and decision ownership first |
| Messages sound like repeated status forms | Remove forced reply slots and stale self-examples; foreground the current question |
| Send uncertainty produces duplicate messages | Record the attempt before sending and reconcile before retry |
| Shared screen is used by two tasks | Bind all access paths to one physical resource identity |
| Correct work is changed during later revisions | Preserve baselines and explicitly record current/locked/replaced requirements |
| Account change loses a session | Bind provider/account/session and resume from saved facts |
| Many tiny steps consume days without a useful result | Let the owner inspect total elapsed work and choose checkable steps |

When refining the template, gather evidence and fix the cause at the appropriate
boundary. A new prohibition, classifier, watcher, or approval role changes how the
system behaves; justify it with an actual unmet need. Keep histories in records
and role manuals focused on responsibilities and useful tools.
