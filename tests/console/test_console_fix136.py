"""Fix 136: the corridor display's new look, one size standard, a waiting array's page.

    python -m pytest -q tests/console/test_console_fix136.py
"""
from nomad.console.app.api.routes import branding, job


def test_the_sites_size_units(monkeypatch):
    for given, said in ((None, "decimal"), ("binary", "binary"), ("decimal", "decimal"), ("TiB", "decimal")):
        console = {} if given is None else {"size_units": given}
        monkeypatch.setattr(branding, "_nomad_config", lambda c=console: {"console": c})
        assert branding.settings()["size_units"] == said


def test_a_waiting_arrays_page_opens():
    for ok in ("92284_[159-771:3%50]", "92284_[1-10]", "123", "123_4", "77@2026-11-18T11:53:16", "77~2"):
        assert job._JOB_ID.match(ok), ok
    for bad in ("1;rm -rf", "abc", "1 OR 1=1", "[1-2]"):
        assert not job._JOB_ID.match(bad), bad
