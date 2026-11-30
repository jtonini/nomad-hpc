"""Fix 100: the corridor display carries the Console's wordmark band and the
institution's logo, as the sidebar and the sign-in page show them.

    python -m pytest -q tests/console/test_console_fix100.py

/api/display says whether [console.branding] has a logo (and one for dark
backgrounds); the page takes the image from /api/branding/logo, which needs no
sign-in (the sign-in page shows it), so the screen's key is never sent for it.
"""
import struct
import zlib

from nomad.console.app.api.routes import display


def png(path):
    raw = b"\x00\xff\xff\xff"
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def test_the_logo_as_the_sign_in_page_has_it(tmp_path, monkeypatch):
    logo = tmp_path / "shield.png"
    png(logo)
    from nomad.console.app.api.routes import branding
    config = {"console": {"branding": {"institution": "Example University",
                                       "unit": ["Academic Research Computing", "IT"], "logo": str(logo)}}}
    monkeypatch.setattr(branding, "_nomad_config", lambda: config)
    assert display._branding() == {"institution": "Example University", "unit": "Academic Research Computing",
                                   "logo": True, "logo_dark": False}
    config["console"]["branding"]["logo_dark"] = str(tmp_path / "missing.png")
    assert display._branding()["logo_dark"] is False          # named, but no image there: not offered
    config["console"]["branding"]["logo_dark"] = str(logo)
    assert display._branding()["logo_dark"] is True


def test_no_branding_no_logo(monkeypatch):
    from nomad.console.app.api.routes import branding
    monkeypatch.setattr(branding, "_nomad_config", lambda: {})
    assert display._branding() == {"institution": "", "unit": "", "logo": False, "logo_dark": False}
