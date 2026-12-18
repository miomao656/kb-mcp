import pathlib

import pytest

from kb_scout import KB


@pytest.fixture
def vault(tmp_path: pathlib.Path) -> KB:
    root = tmp_path / "kb"
    root.mkdir()
    (root / "ops").mkdir()
    (root / "net").mkdir()
    (root / "ops" / "gateway.md").write_text(
        "---\nid: gateway\ntitle: Gateway configuration\nowner: lab\nupdated: 2026-12-01\n"
        "tags: [net, dns]\nhosts: [opnsense]\nkeywords: [gateway, dns]\n---\n\n"
        "# Gateway\n\nThe gateway runs the DNS resolver on port 53. Upstream is 1.1.1.1.\n"
    )
    (root / "ops" / "backup.md").write_text(
        "---\nid: backup\ntitle: Backup runbook\nowner: lab\nupdated: 2026-11-20\n"
        "tags: [ops]\nhosts: [nas]\n---\n\n"
        "# Backup\n\nNightly vzdump job to the NAS. Restore is untested.\n"
    )
    (root / "net" / "switch.md").write_text(
        "---\nid: switch\ntitle: Switch uplink\nowner: lab\nupdated: 2026-10-05\n"
        "tags: [net]\nhosts: [switch]\n---\n\n"
        "# Switch\n\nUplink is 10G to the rack; DNS resolver lives on the gateway.\n"
    )
    return KB(root)
