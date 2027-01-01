"""Fixtures for light-v-structure skill tests.

Parametrized ``light_v_project`` fixture wraps ``instrumented_project`` with
one of two starting states:

* ``empty``   — no ``docs/`` directory at all.
* ``partial`` — sentinel-bearing files pre-seeded under ``docs/`` so the
  "do not overwrite existing files" rule from scaffold mode can be
  verified.

``seed_cr_provider`` seeds a small provider repo for the change request tests.

Canonical-structure inventory and seed content live in ``_helpers.py``.
"""

from __future__ import annotations

import subprocess

import pytest

from _helpers import PARTIAL_SEEDS, scaffold_stub


@pytest.fixture(params=["empty", "partial"], ids=["empty", "partial"])
async def light_v_project(request, instrumented_project):
    """Yield ``(project_dir, query_fn, start_state, preserved_files)``.

    * ``start_state`` is the param id (``"empty"`` or ``"partial"``).
    * ``preserved_files`` is ``{relpath: sentinel_text}``; empty for the
      ``"empty"`` start state.
    """
    project, query_fn = instrumented_project
    start_state = request.param

    preserved: dict[str, str] = {}
    if start_state == "partial":
        for relpath, content in PARTIAL_SEEDS.items():
            target = project / relpath
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            preserved[relpath] = content

    yield project, query_fn, start_state, preserved


PROVIDER_API = '''\
"""Readings API of sensor-store."""

API_VERSION = "0.3.0"

_READINGS = []


def add_reading(sensor, timestamp, value):
    """Store one reading."""
    _READINGS.append((sensor, timestamp, value))


def list_readings(sensor):
    """Return every reading of a sensor, oldest first."""
    return [r for r in _READINGS if r[0] == sensor]
'''

PROVIDER_DESIGN = """\
# Readings API

Clients store and list sensor readings through `readings_api.py`.
`list_readings` returns every reading of one sensor, oldest first. Readings are
kept in memory, in the order they were added.
"""

PROVIDER_PARADIGM = """\
# Paradigm

sensor-store keeps sensor readings for other programs.

## Core Principles

1. Small interface: add an operation only when a client needs it.
"""


@pytest.fixture
def seed_cr_provider():
    """Return ``seed(provider_dir, skill_dir)``, which writes a provider repo.

    The SCMP and ``docs/cr/`` come from the skill's own scaffold stubs.
    """
    def _seed(provider_dir, skill_dir):
        scaffold_md = skill_dir / "scaffold.md"
        scmp = scaffold_stub(scaffold_md, "docs/scmp.md")
        lines = [
            "| Readings API | `readings_api.py` | `API_VERSION` in "
            "`readings_api.py` | A function or argument removed, renamed or "
            "given another meaning |"
            if line.startswith("| % item %") else line
            for line in scmp.splitlines()
        ]
        files = {
            "readings_api.py": PROVIDER_API,
            "docs/paradigm.md": PROVIDER_PARADIGM,
            "docs/design/readings-api.md": PROVIDER_DESIGN,
            "docs/scmp.md": "\n".join(lines) + "\n",
            "docs/cr/README.md": scaffold_stub(scaffold_md, "docs/cr/README.md"),
            "docs/cr/template.md": scaffold_stub(scaffold_md, "docs/cr/template.md"),
        }
        for relpath, content in files.items():
            target = provider_dir / relpath
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

    return _seed


@pytest.fixture
def git_commit_all():
    """Return ``commit(repo, init=False)``, which commits everything in a repo."""
    def _git(repo, *args):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)

    def _commit(repo, init=False):
        if init:
            _git(repo, "init")
            _git(repo, "config", "user.email", "test@test.com")
            _git(repo, "config", "user.name", "Test")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-m", "seed")

    return _commit
