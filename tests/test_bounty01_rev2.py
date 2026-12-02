"""Queue, admission meter, and (when the native module is present) the
revision-2 clauses. The engine half is the same script as
evidence/bounty01_rev2. Mock-Tau unit runs skip that half."""

import importlib.util
import os
import subprocess
import sys

import pytest

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SPEC = importlib.util.spec_from_file_location(
    "bounty01_rev2_evidence",
    os.path.join(_REPO, "scripts", "bounty01_rev2_evidence.py"),
)
ev = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ev)


def test_admission_meter_and_streams():
    for name, text in ev.RULES.items():
        got = ev.meter(text)
        assert got["bytes"] <= 4096
        assert got["comparisons"] <= 64
        assert got["paren_depth"] <= 32
        assert got["max_width"] <= 384
        assert set(got["widths"]) <= {16, 24, 64, 384}
    assert ev.stream_collisions()["input_overlap"] == []


def test_queue_caps_and_fifo():
    report = ev.queue_report()
    assert report["24_distinct"]["served_per_block"] == [8, 8, 8]
    assert report["40_one_text"]["served_per_block"] == [16, 16, 8]
    assert report["40_distinct"]["served_per_block"] == [8, 8, 8, 8, 8]
    # The oldest id is served in the first block, never passed.
    assert report["24_distinct"]["first_ids"][0] == 0
    assert report["40_distinct"]["last_block_ids"][0] == 32


def _native_tau():
    try:
        proc = subprocess.run(
            [sys.executable, "-c",
             "import tau_native; assert tau_native.load_tau_module() is not None"],
            capture_output=True, text=True, timeout=120,
            env={**os.environ, "TAU_FORCE_TEST": "0", "PYTHONPATH": _REPO},
            cwd=_REPO,
        )
        return proc.returncode == 0
    except Exception:
        return False


@pytest.mark.skipif(not _native_tau(), reason="native tau module not available")
def test_clauses_on_the_native_engine():
    payload, _stderr = ev.run_engine()
    ev.check(payload)
    comp = ev.composition_from(payload)
    assert comp["conserves_1000"] is True
    assert comp["carol_draws"] == 100
    assert comp["proposer_clock_fee"] == 1
