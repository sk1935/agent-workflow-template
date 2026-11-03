# Maintaining the template

[简体中文](CONTRIBUTING.zh-CN.md)

Keep the template domain-neutral and bilingual. Read the architecture and coverage
table before changing roles. Preserve one owner for each decision. Improve current
facts and role guidance before adding extra decision-making components.

Changes to code, schemas, examples, and manuals should agree. Update the paired
English and Chinese files in the same change. Keep field names language-neutral.
Describe implementation boundaries accurately; a protocol is not a working connector.

Use fictional examples. Keep runtime state, real messages, credentials, account
profiles, attachments, and device configuration out of Git. This repository has
its own clean history and no bundled private operational data.

Run:

```bash
python3 -m pip install -e '.[dev]'
python3 -m unittest discover -s tests -v
python3 scripts/check_docs.py
```

Test user-visible behavior and meaningful failure recovery. A regex recognizing a
particular sentence is not a communication-quality test. Avoid adding tests that
only preserve incidental implementation details.

Back up state before changing storage version. Unknown versions must fail visibly;
never reset them to redispatch work. A new external adapter needs its own verified
environment, credential handling, authorization boundary, and end-to-end evidence.

The page in `src/agent_workflow/web/` (viewer and studio) has no build step. `bloub.js` is a
vendored third-party bundle (see [NOTICE.md](NOTICE.md)); replace it as a whole from
upstream instead of editing it, and update the commit recorded in its header and in
the notice. Refresh the screenshots in `docs/images/` when the page changes visibly.
The desktop shell lives in `desktop/`; see [Desktop app](docs/en/desktop.md) for building it.
