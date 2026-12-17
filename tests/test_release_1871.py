# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.87.1: `nomad console demo-files` where pip put the nomad command away
from its Python (a system Python: the command in /usr/local/bin, the Python
in /usr/bin). 1.87.0 stopped there ("this Python has no nomad command
beside it"); GitHub's Rocky Linux check is such a place."""
from __future__ import annotations

import sys

from click.testing import CliRunner

from nomad.console import demo_visits as D


def _files(monkeypatch, argv, *more):
    from nomad.cli import cli
    monkeypatch.setattr(D, "nomad_script", lambda: list(argv))
    return CliRunner().invoke(cli, ["console", "demo-files", "--console-account", "nomad", *more])


def test_with_the_command_beside_its_python(monkeypatch):
    r = _files(monkeypatch, ["/opt/nomad/venv/bin/nomad"], "--print", "unit")
    assert r.exit_code == 0, r.output
    assert "ExecStart=/opt/nomad/venv/bin/nomad demo-visit --instance %i\n" in r.output
    r = _files(monkeypatch, ["/opt/nomad/venv/bin/nomad"])
    assert "sudo -u nomad -H /opt/nomad/venv/bin/nomad console demo-files" in r.output


def test_with_the_command_elsewhere_its_python_runs_it(monkeypatch):
    r = _files(monkeypatch, ["/usr/bin/python3.11", "-m", "nomad.cli"], "--print", "unit")
    assert r.exit_code == 0, r.output
    assert "ExecStart=/usr/bin/python3.11 -m nomad.cli demo-visit --instance %i\n" in r.output
    r = _files(monkeypatch, ["/usr/bin/python3.11", "-m", "nomad.cli"])
    assert r.exit_code == 0 and "sudo -u nomad -H /usr/bin/python3.11 -m nomad.cli console demo-files" in r.output


def test_a_path_with_a_space_is_quoted():
    assert D.command_line(["/opt/my nomad/bin/python", "-m", "nomad.cli"]) == '"/opt/my nomad/bin/python" -m nomad.cli'
    assert D.unit_file("/x/nomad").count("ExecStart=/x/nomad demo-visit") == 1


def test_whatever_this_python_is():
    from nomad.cli import cli
    r = CliRunner().invoke(cli, ["console", "demo-files", "--console-account", "nomad", "--print", "unit"])
    assert r.exit_code == 0, r.output
    line = next(x for x in r.output.splitlines() if x.startswith("ExecStart="))
    assert line.endswith(" demo-visit --instance %i") and (sys.executable in line or line.split()[0].endswith("nomad"))
