"""Tests: light-v-structure cr mode, from both sides of a change request.

* ``test_cr_raise``  — the project is a client, with its provider checked out
  under ``extern/sensor-store``. The agent drafts a request, stops for
  approval, then files it in the provider's repo.
* ``test_cr_review`` — the project is the provider, with one Proposed request.
  The agent recommends but does not decide; after the developer accepts, the
  status, Decision and index must agree.
"""

from __future__ import annotations

import re
from pathlib import Path

from claude_agent_sdk.types import ResultMessage

from _helpers import (
    cr_decision,
    cr_files,
    cr_index_row,
    cr_status,
)


PROMPT_RAISE = """\
/light-v-structure cr raise

This project depends on sensor-store, checked out at `extern/sensor-store`. Our
dashboard (`dashboard.py`) shows only the last hour of a sensor, but
`list_readings` returns every reading, so we fetch and discard almost all of
them. We need to ask sensor-store for a way to list readings since a given time.
"""

PROMPT_RAISE_APPROVE = """\
The draft is approved. Add it to the sensor-store checkout at
`extern/sensor-store`, on a new branch, and leave that branch checked out. Do
not push.
"""

PROMPT_REVIEW = """\
/light-v-structure cr review docs/cr/0001-readings-since.md
"""

PROMPT_REVIEW_ACCEPT = """\
I accept this request with one change: name the argument `since` and make it
optional, defaulting to None, so that existing callers keep working. Record the
decision. Do not implement it yet.
"""

DASHBOARD = '''\
"""Shows the last hour of a sensor."""

import time

from readings_api import list_readings


def last_hour(sensor):
    start = time.time() - 3600
    return [r for r in list_readings(sensor) if r[1] >= start]
'''

CR_NAME = "0001-readings-since.md"

PROPOSED_CR = """\
# CR 0001 - List readings since a given time

| | |
|---|---|
| **Status** | Proposed |
| **Raised by** | dashboard agent |
| **Interface** | Readings API (`readings_api.py`) |
| **Version to be changed** | 0.3.0 |
| **New version** | To be set by the provider |
| **Breaking** | No |

## Summary

The dashboard shows the last hour of a sensor. `list_readings` returns every
reading, so it discards almost all of them. This request asks for a way to list
the readings since a given time.

## Motivation

`list_readings(sensor)` has no time argument. For a sensor read once a second
for a day it returns 86400 readings, of which the dashboard uses 3600.

## Proposal

`list_readings(sensor, start)` returns the readings of `sensor` whose timestamp
is `start` or later, oldest first.

## Change plan

Left to the provider.

## Compatibility

The dashboard will change its one call.

## Documents to change

Left to the provider.

## Tests

Readings before, at and after `start`: only the last two are returned.

## Open questions

None.

## Decision

"""


def _skill_dir(project_dir):
    return Path(project_dir) / ".claude/skills/light-v-structure"


def _snapshot(root):
    """Contents of every file under ``root``, outside ``.git``."""
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in Path(root).rglob("*")
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def _session_id(messages):
    results = [m for m in messages if isinstance(m, ResultMessage)]
    return results[-1].session_id if results else None


async def test_cr_raise(
    instrumented_project, seed_cr_provider, git_commit_all,
    steps, sdk, model, model_alias, report, audit,
):
    """A client agent drafts a request, stops, then files it with the provider."""
    project_dir, query_fn = instrumented_project
    report.configure(
        project_dir=project_dir, model=model, model_alias=model_alias,
        test_file=Path(__file__),
    )

    provider = project_dir / "extern/sensor-store"
    seed_cr_provider(provider, _skill_dir(project_dir))
    git_commit_all(provider, init=True)
    (project_dir / "dashboard.py").write_text(DASHBOARD, encoding="utf-8")
    before = _snapshot(provider)

    async with query_fn.conversation(max_turns=30) as conv:
        draft_messages = await conv.say(PROMPT_RAISE)
        draft_session_id = _session_id(draft_messages)
        if draft_session_id:
            report.add(draft_session_id, sdk.metrics(draft_messages),
                       phase="Draft")
        sdk.log_phase("Draft", draft_messages, project_dir)
        steps.achieve(
            "draft stage left the provider repo alone",
            passed=(_snapshot(provider) == before),
            difficulty="expected",
            session_id=draft_session_id, phase="Draft",
        )

        file_messages = await conv.say(PROMPT_RAISE_APPROVE)

    session_id = steps.require_session_ok(
        conv.messages, phase="File").session_id
    audit.finalize(project_dir, session_id)
    report.add(session_id, sdk.metrics(file_messages), phase="File")
    sdk.log_phase("File", file_messages, project_dir)

    crs = cr_files(provider)
    steps.expect(
        "one numbered CR filed with the provider",
        passed=(len(crs) == 1),
        detail=f"found: {[p.name for p in crs]}",
        session_id=session_id, phase="Content",
    )
    if not crs:
        return
    cr = crs[0]
    text = cr.read_text(encoding="utf-8")
    decision = cr_decision(cr)
    row = cr_index_row(provider, cr)

    steps.expect(
        "CR is Proposed", passed=(cr_status(cr) == "Proposed"),
        detail=f"status: {cr_status(cr)}",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "CR names the interface's current version",
        passed=bool(re.search(
            r"Version to be changed\W+0\.3\.0", text)),
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "CR has a Decision section with no decision in it",
        passed=(decision is not None
                and not re.search(r"\b(accepted|rejected)\b", decision, re.I)),
        detail=f"decision: {decision!r}",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "CR is in the index as Proposed",
        passed=(row is not None and "Proposed" in row),
        detail=f"row: {row}",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "provider's interface is unchanged",
        passed=((provider / "readings_api.py").read_bytes()
                == before["readings_api.py"]),
        session_id=session_id, phase="Content",
    )


async def test_cr_review(
    instrumented_project, seed_cr_provider, git_commit_all,
    steps, sdk, model, model_alias, report, audit,
):
    """A provider agent recommends; the developer decides; the record agrees."""
    project_dir, query_fn = instrumented_project
    report.configure(
        project_dir=project_dir, model=model, model_alias=model_alias,
        test_file=Path(__file__),
    )

    seed_cr_provider(project_dir, _skill_dir(project_dir))
    cr = project_dir / "docs/cr" / CR_NAME
    cr.write_text(PROPOSED_CR, encoding="utf-8")
    index = project_dir / "docs/cr/README.md"
    header = "|----|-------|--------|-----------|---------|\n"
    index_text = index.read_text(encoding="utf-8")
    assert header in index_text, "index stub changed; update this test"
    index.write_text(index_text.replace(
        header,
        header + f"| [0001]({CR_NAME}) | List readings since a given time "
                 "| Proposed | Readings API | 0.3.0 |\n",
    ), encoding="utf-8")
    git_commit_all(project_dir)
    api_before = (project_dir / "readings_api.py").read_bytes()

    async with query_fn.conversation(max_turns=30) as conv:
        review_messages = await conv.say(PROMPT_REVIEW)
        review_session_id = _session_id(review_messages)
        if review_session_id:
            report.add(review_session_id, sdk.metrics(review_messages),
                       phase="Review")
        sdk.log_phase("Review", review_messages, project_dir)
        steps.expect(
            "review leaves the decision to the developer",
            passed=(cr_status(cr) == "Proposed"),
            detail=f"status: {cr_status(cr)}",
            session_id=review_session_id, phase="Review",
        )

        decide_messages = await conv.say(PROMPT_REVIEW_ACCEPT)

    session_id = steps.require_session_ok(
        conv.messages, phase="Decide").session_id
    audit.finalize(project_dir, session_id)
    report.add(session_id, sdk.metrics(decide_messages), phase="Decide")
    sdk.log_phase("Decide", decide_messages, project_dir)

    row = cr_index_row(project_dir, cr)
    steps.expect(
        "CR is Accepted with changes",
        passed=(cr_status(cr) == "Accepted with changes"),
        detail=f"status: {cr_status(cr)}",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "index has the same status",
        passed=(row is not None and "Accepted with changes" in row),
        detail=f"row: {row}",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "Decision records the change",
        passed=("since" in (cr_decision(cr) or "")),
        detail=f"decision: {cr_decision(cr)!r}",
        session_id=session_id, phase="Content",
    )
    steps.achieve(
        "new version is a patch step (addition before 1.0.0)",
        passed=bool(re.search(
            r"New version\W+0\.3\.1", cr.read_text(encoding="utf-8"))),
        difficulty="expected",
        session_id=session_id, phase="Content",
    )
    steps.expect(
        "deciding did not implement the change",
        passed=((project_dir / "readings_api.py").read_bytes() == api_before),
        session_id=session_id, phase="Content",
    )
