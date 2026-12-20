"""Live patches mount only with a manifest signed by the release key, not just matching hashes."""
import base64
import json

from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives import serialization

import auto_updater


def _make_patch(tmp_path, sign_with=None):
    patch = tmp_path / "_live_patches"
    patch.mkdir()
    eng = patch / "remaster_engine.py"
    eng.write_text("MARKER = 'patched'\n", encoding="utf-8")
    manifest = {"version": "99.0.0", "files": {"remaster_engine.py": auto_updater.hash_file_sha256(eng)}}
    (patch / "VERSION.json").write_text(json.dumps(manifest), encoding="utf-8")
    if sign_with is not None:
        sig = sign_with.sign(auto_updater.canonical_json_bytes(manifest))
        (patch / "VERSION.json.sig").write_text(base64.b64encode(sig).decode(), encoding="utf-8")
    return patch


def _pub_b64(key):
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def _wire(monkeypatch, patch, pub_b64):
    monkeypatch.setattr(auto_updater, "has_newer_live_patch", lambda: True)
    monkeypatch.setattr(auto_updater, "resolve_live_patch_dir", lambda: patch)
    monkeypatch.setattr(auto_updater, "UPDATE_PUBLIC_KEY_B64", pub_b64)
    monkeypatch.delenv("PHARMAKON_STATIC_DIR", raising=False)


def test_unsigned_patch_with_valid_hashes_is_not_mounted(tmp_path, monkeypatch):
    key = ed25519.Ed25519PrivateKey.generate()
    patch = _make_patch(tmp_path, sign_with=None)
    _wire(monkeypatch, patch, _pub_b64(key))
    assert auto_updater.activate_live_patches() is False


def test_patch_signed_by_other_key_is_not_mounted(tmp_path, monkeypatch):
    ours, theirs = ed25519.Ed25519PrivateKey.generate(), ed25519.Ed25519PrivateKey.generate()
    patch = _make_patch(tmp_path, sign_with=theirs)
    _wire(monkeypatch, patch, _pub_b64(ours))
    assert auto_updater.activate_live_patches() is False


def test_patch_signed_by_release_key_is_mounted(tmp_path, monkeypatch):
    import sys
    key = ed25519.Ed25519PrivateKey.generate()
    patch = _make_patch(tmp_path, sign_with=key)
    _wire(monkeypatch, patch, _pub_b64(key))
    # Mounting rebinds remaster_engine in sys.modules and on gui.server / __main__:
    # register the originals so monkeypatch puts them back for the tests that follow.
    if "remaster_engine" in sys.modules:
        monkeypatch.setitem(sys.modules, "remaster_engine", sys.modules["remaster_engine"])
    else:
        monkeypatch.delitem(sys.modules, "remaster_engine", raising=False)
    for mod_key in ("gui.server", "__main__"):
        m = sys.modules.get(mod_key)
        if m is not None and hasattr(m, "remaster_engine"):
            monkeypatch.setattr(m, "remaster_engine", m.remaster_engine)
    assert auto_updater.activate_live_patches() is True
    assert getattr(sys.modules["remaster_engine"], "MARKER", None) == "patched"


def test_update_fetch_uses_certifi_trust_store(monkeypatch):
    """Update checks must not depend on the OS trust store (python.org Python on macOS has none)."""
    import certifi
    seen = {}

    class _Resp:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"ok"

    def fake_urlopen(req, timeout=None, context=None):
        seen["context"] = context
        return _Resp()

    monkeypatch.setattr(auto_updater.urllib.request, "urlopen", fake_urlopen)
    assert auto_updater._fetch_bytes("https://example.invalid/VERSION.json", 1.0) == b"ok"
    ctx = seen["context"]
    assert ctx is not None and ctx.verify_mode == auto_updater.ssl.CERT_REQUIRED
    assert ctx.cert_store_stats()["x509_ca"] > 0
    assert certifi.where()
