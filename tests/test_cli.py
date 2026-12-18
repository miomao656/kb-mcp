import pytest

from kb_scout import __version__
from kb_scout.cli import main


def test_cli_delete_roundtrip(vault):
    (vault.root / "_meta").mkdir(exist_ok=True)
    vault.token_file.write_text("secret")
    argv = ["--root", str(vault.root), "--token-file", str(vault.token_file),
            "delete", "backup", "--token", "secret", "--reason", "cli test"]
    assert main(argv) == 0
    assert not (vault.root / "ops" / "backup.md").exists()
    # without a token the same call fails
    assert main(argv[:6]) == 1


def test_cli_version(capsys):
    with pytest.raises(SystemExit) as ei:
        main(["--version"])
    assert ei.value.code == 0
    assert __version__ in capsys.readouterr().out