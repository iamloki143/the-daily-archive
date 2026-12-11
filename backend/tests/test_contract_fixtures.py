"""The frontend's contract fixtures are REAL API output. If the API's response shape changes, regenerate them:

    python scripts/export_contract_fixtures.py ../frontend/src/test/contract

This test fails when the committed fixtures and the live API disagree about which fields exist.
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
COMMITTED = BACKEND.parent / "frontend" / "src" / "test" / "contract"


def shape(value, path=""):
    """Set of 'path:type' facts. null is ignored (optional fields), list shape = union over elements."""
    out = set()
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(f"{path}.{k}")
            out |= shape(v, f"{path}.{k}")
    elif isinstance(value, list):
        for item in value[:5]:
            out |= shape(item, f"{path}[]")
    return out


@pytest.mark.skipif(not COMMITTED.exists(), reason="frontend fixtures not present (backend-only checkout)")
def test_committed_frontend_fixtures_match_the_live_api_shape(tmp_path):
    done = subprocess.run([sys.executable, "scripts/export_contract_fixtures.py", str(tmp_path)], cwd=BACKEND,
                          capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    assert done.returncode == 0, done.stderr[-1500:]
    problems = []
    for fresh in sorted(tmp_path.glob("*.json")):
        old = COMMITTED / fresh.name
        assert old.exists(), f"missing committed fixture {fresh.name}"
        a, b = shape(json.loads(old.read_text())), shape(json.loads(fresh.read_text()))
        # keys present in the committed fixture but never emitted by the API (renamed/removed) are the dangerous drift
        gone = sorted(a - b)
        added = sorted(b - a)
        if gone or added:
            problems.append(f"{fresh.name}: removed={gone[:6]} added={added[:6]}")
    assert not problems, "API shape drifted from the frontend contract fixtures:\n" + "\n".join(problems)
