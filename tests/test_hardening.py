"""Cross-platform lock fallback and configurable freshness for production use."""
import argparse

from kb_scout import KB, cli, core


def test_windows_lock_fallback_uses_msvcrt(tmp_path, monkeypatch):
    calls = []

    class FakeMsvcrt:
        LK_LOCK = 1
        LK_UNLCK = 2

        def locking(self, fd, mode, count):
            calls.append((mode, count))

    monkeypatch.setattr(core, "fcntl", None)
    monkeypatch.setattr(core, "msvcrt", FakeMsvcrt())
    kb = KB(tmp_path)
    with kb._file_lock():
        pass
    assert calls == [(1, 1), (2, 1)]
    assert (kb.meta / "index.db.lock").stat().st_size == 1


def test_build_kb_reindex_interval_from_arg_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("KB_REINDEX_INTERVAL", raising=False)
    args = argparse.Namespace(root=str(tmp_path), index=None, token_file=None,
                              reindex_interval=2.5)
    assert cli.build_kb(args).reindex_interval == 2.5
    monkeypatch.setenv("KB_REINDEX_INTERVAL", "0")
    args = argparse.Namespace(root=str(tmp_path), index=None, token_file=None)
    assert cli.build_kb(args).reindex_interval == 0.0
    monkeypatch.setenv("KB_REINDEX_INTERVAL", "not-a-number")
    assert cli.build_kb(args).reindex_interval == 30.0


def test_kb_rejects_negative_interval_by_clamping(tmp_path):
    assert KB(tmp_path, reindex_interval=-5).reindex_interval == 0.0
