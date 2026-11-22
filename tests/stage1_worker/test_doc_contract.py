import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = "51c4b881db5509dc7d9d8457ec9823b0138546cf"
PATTERN = re.compile(r"51c4b88[0-9a-f]*")


def test_base_sha_is_full_and_equal_everywhere():
    documents = [
        ROOT / "docs" / "reports" / "stage1-worker-gui-v02-report.md",
        ROOT / "docs" / "stage1" / "07-sub-prd-worker-lease-gui-v02.md",
    ]
    found = 0
    for document in documents:
        text = document.read_text(encoding="utf-8")
        for match in PATTERN.findall(text):
            found += 1
            assert len(match) == 40, (document.name, match, len(match))
            assert match == EXPECTED, (document.name, match)
    assert found >= 2