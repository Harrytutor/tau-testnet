#!/usr/bin/env python3
"""Run the bounty 01 revision-2 clauses on the pinned Tau engine.

The engine is tau-lang 6ea436e8 (the pin in IDNI/tau-testnet
Dockerfile.standalone on 2026-12-02). This script builds each clause
with the node's TauInterface, steps the rent, split, allowance and
composition cases, replays them on a fresh interpreter, and writes
evidence/bounty01_rev2/results.json.

It does not apply blocks. The bookkeeping around the steps (balances,
the fee reserve, the queue) is this harness. The amounts and
destinations come from the engine.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EVIDENCE = REPO / "evidence" / "bounty01_rev2"
GENESIS = REPO / "genesis.tau"
PIN = "6ea436e8d3113a7d90635b9d06113e5bc506176c"

# 48-byte keys, 96 hex chars. The node does not treat these as slots.
ALICE = "aa" * 48
BOB = "bb" * 48
CAROL = "cc" * 48
DAVE = "dd" * 48
SHOP = "ee" * 48

OPEN = 1796083200  # 2026-12-01 00:00 UTC
WEEK = 604800
DEADLINE = 1798761600  # 2027-01-01 00:00 UTC
DEC2 = OPEN + 86400
DEC9 = OPEN + 8 * 86400
NOV30 = OPEN - 86400
CLOCK_FEE = 1
RESERVE = 4

# One action. Widths are 16, 24, 64 or 384. Streams start at 200,
# above main's reserved inputs and above i26 (custom inputs).
OUTPUTS = (200, 201, 202, 203, 204, 205, 206)


def _copy_regs(wake: str) -> str:
    return (
        f"(o204[t]:bv[24] = i217[t]:bv[24]) && "
        f"(o205[t]:bv[64] = i218[t]:bv[64]) && "
        f"(o206[t]:bv[64] = {wake})"
    )


def _zero(dest: str, wake: str = "i218[t]:bv[64]") -> str:
    return (
        "(o200[t]:bv[24] = { 0 }:bv[24]) && "
        f"(o201[t]:bv[384] = {dest}) && "
        "(o202[t]:bv[16] = { 0 }:bv[16]) && "
        "(o203[t]:bv[24] = { 0 }:bv[24]) && "
        + _copy_regs(wake)
    )


# Split: a fifth of an arrival is held under clause 2. The destination
# is the parameter key the clause copies. Four units are reserved for
# later clock steps. Every other trigger pays nothing.
SPLIT = (
    "always ( (i200[t]:bv[16] = { 1 }:bv[16]) ? ( "
    "(o200[t]:bv[24] = i201[t]:bv[24] / { 5 }:bv[24]) && "
    "(o201[t]:bv[384] = i222[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 2 }:bv[16]) && "
    "(o203[t]:bv[24] = { 4 }:bv[24]) && "
    + _copy_regs("{ 0 }:bv[64]")
    + " ) : ( "
    + _zero("i205[t]:bv[384]", "{ 0 }:bv[64]")
    + " ) )."
)

# Rent: a constant pubkey, written by the clause, is paid the amount
# parameter every 7 days from time parameter 0. At time parameter 1 the
# clock pays whatever balance remains to the owner and sleeps. A due
# point with too little balance pays nothing and moves on.
RENT = (
    "always ( (i200[t]:bv[16] = { 4 }:bv[16]) ? ( "
    "(o200[t]:bv[24] = { 0 }:bv[24]) && "
    "(o201[t]:bv[384] = i205[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = { 0 }:bv[24]) && "
    "(o205[t]:bv[64] = i220[t]:bv[64]) && "
    "(o206[t]:bv[64] = i220[t]:bv[64])"
    " ) : ( ((i200[t]:bv[16] = { 3 }:bv[16]) && "
    "(i209[t]:bv[64] >= i221[t]:bv[64])) ? ( "
    "(o200[t]:bv[24] = i204[t]:bv[24]) && "
    "(o201[t]:bv[384] = i205[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = i217[t]:bv[24]) && "
    "(o205[t]:bv[64] = i218[t]:bv[64]) && "
    "(o206[t]:bv[64] = { 0 }:bv[64])"
    " ) : ( ((i200[t]:bv[16] = { 3 }:bv[16]) && "
    "(i209[t]:bv[64] >= i218[t]:bv[64]) && "
    "(i204[t]:bv[24] >= i219[t]:bv[24])) ? ( "
    "(o200[t]:bv[24] = i219[t]:bv[24]) && "
    f"(o201[t]:bv[384] = {{ #x{DAVE} }}:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = i217[t]:bv[24]) && "
    "(o205[t]:bv[64] = (i218[t]:bv[64] + { 604800 }:bv[64])) && "
    "(o206[t]:bv[64] = (i218[t]:bv[64] + { 604800 }:bv[64]))"
    " ) : ( ((i200[t]:bv[16] = { 3 }:bv[16]) && "
    "(i209[t]:bv[64] >= i218[t]:bv[64])) ? ( "
    "(o200[t]:bv[24] = { 0 }:bv[24]) && "
    "(o201[t]:bv[384] = i205[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = i217[t]:bv[24]) && "
    "(o205[t]:bv[64] = (i218[t]:bv[64] + { 604800 }:bv[64])) && "
    "(o206[t]:bv[64] = (i218[t]:bv[64] + { 604800 }:bv[64]))"
    " ) : ( "
    + _zero("i205[t]:bv[384]", "i218[t]:bv[64]")
    + " ) ) ) ) )."
)

# Allowance: the beneficiary may draw the request's destination, up to
# the amount parameter per week, after time parameter 0, and not from
# time parameter 1. The clock then pays the remainder to the owner.
ALLOWANCE = (
    "always ( (i200[t]:bv[16] = { 4 }:bv[16]) ? ( "
    "(o200[t]:bv[24] = { 0 }:bv[24]) && "
    "(o201[t]:bv[384] = i205[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = { 0 }:bv[24]) && "
    "(o205[t]:bv[64] = { 0 }:bv[64]) && "
    "(o206[t]:bv[64] = i221[t]:bv[64])"
    " ) : ( ((i200[t]:bv[16] = { 3 }:bv[16]) && "
    "(i209[t]:bv[64] >= i221[t]:bv[64])) ? ( "
    "(o200[t]:bv[24] = i204[t]:bv[24]) && "
    "(o201[t]:bv[384] = i205[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = i217[t]:bv[24]) && "
    "(o205[t]:bv[64] = i218[t]:bv[64]) && "
    "(o206[t]:bv[64] = { 0 }:bv[64])"
    " ) : ( ((i200[t]:bv[16] = { 2 }:bv[16]) && "
    "(i202[t]:bv[384] = i206[t]:bv[384]) && "
    "(i209[t]:bv[64] >= i220[t]:bv[64]) && "
    "(i209[t]:bv[64] < i221[t]:bv[64]) && "
    "(((i209[t]:bv[64] - i208[t]:bv[64]) / { 604800 }:bv[64]) = i218[t]:bv[64]) && "
    "(i217[t]:bv[24] <= i219[t]:bv[24]) && "
    "(i201[t]:bv[24] <= (i219[t]:bv[24] - i217[t]:bv[24])) && "
    "(i201[t]:bv[24] <= i204[t]:bv[24])) ? ( "
    "(o200[t]:bv[24] = i201[t]:bv[24]) && "
    "(o201[t]:bv[384] = i203[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = (i217[t]:bv[24] + i201[t]:bv[24])) && "
    "(o205[t]:bv[64] = i218[t]:bv[64]) && "
    "(o206[t]:bv[64] = i221[t]:bv[64])"
    " ) : ( ((i200[t]:bv[16] = { 2 }:bv[16]) && "
    "(i202[t]:bv[384] = i206[t]:bv[384]) && "
    "(i209[t]:bv[64] >= i220[t]:bv[64]) && "
    "(i209[t]:bv[64] < i221[t]:bv[64]) && "
    "(((i209[t]:bv[64] - i208[t]:bv[64]) / { 604800 }:bv[64]) != i218[t]:bv[64]) && "
    "(i201[t]:bv[24] <= i219[t]:bv[24]) && "
    "(i201[t]:bv[24] <= i204[t]:bv[24])) ? ( "
    "(o200[t]:bv[24] = i201[t]:bv[24]) && "
    "(o201[t]:bv[384] = i203[t]:bv[384]) && "
    "(o202[t]:bv[16] = { 0 }:bv[16]) && "
    "(o203[t]:bv[24] = { 0 }:bv[24]) && "
    "(o204[t]:bv[24] = i201[t]:bv[24]) && "
    "(o205[t]:bv[64] = ((i209[t]:bv[64] - i208[t]:bv[64]) / { 604800 }:bv[64])) && "
    "(o206[t]:bv[64] = i221[t]:bv[64])"
    " ) : ( "
    + _zero("i205[t]:bv[384]", "i221[t]:bv[64]")
    + " ) ) ) ) )."
)

RULES = {"split": SPLIT, "rent": RENT, "allowance": ALLOWANCE}

# Same expression as consensus/rule_offers.py: assignments count, because
# a bare "=" is a comparison in that screen.
_CMP = re.compile(r"!=|<=|>=|(?<![-<])>|<(?!-)|=")
_WIDTH = re.compile(r"bv\[\s*(\d+)\s*\]")


def meter(text: str) -> dict:
    widths = sorted({int(n) for n in _WIDTH.findall(text)})
    depth = deepest = 0
    for ch in text:
        if ch == "(":
            depth += 1
            deepest = max(deepest, depth)
        elif ch == ")":
            depth = max(depth - 1, 0)
    return {
        "bytes": len(text.encode()),
        "comparisons": len(_CMP.findall(text)),
        "paren_depth": deepest,
        "widths": widths,
        "max_width": max(widths) if widths else 0,
    }


def base_inputs(**over) -> dict:
    row = {
        "200": "0",
        "201": "0",
        "202": f"#x{ALICE}",
        "203": f"#x{SHOP}",
        "204": "0",
        "205": f"#x{ALICE}",
        "206": f"#x{CAROL}",
        "207": f"#x{BOB}",
        "208": str(OPEN),
        "209": str(OPEN),
        "210": "2026",
        "211": "12",
        "212": "1",
        "213": "31",
        "214": "31",
        "215": str(OPEN),
        "216": str(DEADLINE),
        "217": "0",
        "218": "0",
        "219": "100",
        "220": str(OPEN),
        "221": str(DEADLINE),
        "222": f"#x{CAROL}",
    }
    row.update({k: str(v) for k, v in over.items()})
    return row


def split_cases():
    return [
        ("arrival_1000", base_inputs(**{"200": "1", "201": "1000"})),
        ("arrival_101", base_inputs(**{"200": "1", "201": "101"})),
        ("not_arrival", base_inputs(**{"200": "2", "201": "1000"})),
    ]


def rent_cases():
    first = str(OPEN)
    return [
        ("created", base_inputs(**{"200": "4", "219": "100", "220": first, "221": str(DEADLINE)})),
        ("due_paid", base_inputs(**{
            "200": "3", "204": "500", "209": first, "218": first,
            "219": "100", "220": first, "221": str(DEADLINE),
        })),
        ("due_short", base_inputs(**{
            "200": "3", "204": "0", "209": str(OPEN + WEEK),
            "218": str(OPEN + WEEK), "219": "100",
            "220": first, "221": str(DEADLINE),
        })),
        ("refund", base_inputs(**{
            "200": "3", "204": "50", "209": str(DEADLINE),
            "218": str(DEADLINE), "219": "100",
            "220": first, "221": str(DEADLINE),
        })),
    ]


def allowance_cases():
    common = {
        "204": "200", "208": str(OPEN), "219": "100",
        "220": str(OPEN), "221": str(DEADLINE), "206": f"#x{CAROL}",
    }
    return [
        ("created", base_inputs(**{"200": "4", **common})),
        ("before_open", base_inputs(**{"200": "2", "201": "40", "202": f"#x{CAROL}", "209": str(NOV30), **common})),
        ("week0_40", base_inputs(**{"200": "2", "201": "40", "202": f"#x{CAROL}", "209": str(DEC2), "217": "0", "218": "0", **common})),
        ("week0_70", base_inputs(**{"200": "2", "201": "70", "202": f"#x{CAROL}", "209": str(DEC2), "217": "40", "218": "0", **common})),
        ("week1_60", base_inputs(**{"200": "2", "201": "60", "202": f"#x{CAROL}", "209": str(DEC9), "217": "40", "218": "0", **common})),
        ("stranger", base_inputs(**{"200": "2", "201": "10", "202": f"#x{BOB}", "209": str(DEC2), **common})),
        ("refund", base_inputs(**{**common, "200": "3", "209": str(DEADLINE), "204": "100", "217": "60", "218": "1"})),
    ]


def composition_plan():
    """Inputs for split-then-allowance. Registers are filled from the
    engine output of the previous step by the parent, not here."""
    return [
        ("split", "fund", base_inputs(**{"200": "1", "201": "1000"})),
        ("allowance", "created", base_inputs(**{
            "200": "4", "204": "200", "208": str(OPEN), "219": "100",
            "220": str(OPEN), "221": str(DEADLINE),
        })),
        ("allowance", "too_early", None),
        ("allowance", "draw40", None),
        ("allowance", "draw70", None),
        ("allowance", "draw60", None),
        ("allowance", "refund", None),
    ]


def serve_queue(items, step_cap=16, text_cap=8):
    """Strict FIFO by (due_height, holding_id). Stop when the next item
    would exceed either cap. Do not skip ahead."""
    pending = sorted(items, key=lambda h: (h["due"], h["id"]))
    blocks = []
    while pending:
        served = []
        texts = set()
        rest = []
        stopped = False
        for h in pending:
            if stopped:
                rest.append(h)
                continue
            new_text = h["text"] not in texts
            if len(served) >= step_cap or (new_text and len(texts) >= text_cap):
                stopped = True
                rest.append(h)
                continue
            served.append(h["id"])
            texts.add(h["text"])
        if not served:
            raise RuntimeError("queue made no progress")
        blocks.append({"served": served, "texts": sorted(texts)})
        pending = rest
    return blocks


def queue_report():
    def items(n, texts):
        return [{"id": i, "due": 1, "text": texts(i)} for i in range(n)]
    cases = {
        "24_distinct": items(24, lambda i: f"t{i}"),
        "40_one_text": items(40, lambda i: "rent"),
        "40_distinct": items(40, lambda i: f"t{i}"),
    }
    out = {}
    for name, rows in cases.items():
        blocks = serve_queue(rows)
        out[name] = {
            "blocks": len(blocks),
            "served_per_block": [len(b["served"]) for b in blocks],
            "first_ids": blocks[0]["served"][:4],
            "last_block_ids": blocks[-1]["served"][:4],
        }
    return out


def stream_collisions():
    sys.path.insert(0, str(REPO))
    import tau_defs
    used_in = set(range(200, 223))
    used_out = set(OUTPUTS)
    reserved_in = set(tau_defs.RESERVED_STREAMS)
    reserved_in |= set(tau_defs.EXTRA_RESERVED_OPERATION_KEYS)
    reserved_in |= set(tau_defs.approval_slot_indices())
    reserved_in.add(tau_defs.COOLDOWN_STREAM_INDEX)
    reserved_in.add(tau_defs.REQUEST_CUSTOM_INPUT_MIN)
    return {
        "input_overlap": sorted(used_in & reserved_in),
        "custom_input_min": tau_defs.REQUEST_CUSTOM_INPUT_MIN,
        "outputs": sorted(used_out),
        "max_width": 384,
    }


# --- engine child -----------------------------------------------------------

_CHILD = r'''
import json, os, sys, time
os.environ["TAU_FORCE_TEST"] = "0"
mod = os.environ.get("TAU_MODULE_DIR")
if mod:
    sys.path.insert(0, mod)
sys.path.insert(0, os.environ["REPO"])
import tau_native

spec = json.loads(sys.argv[1])
genesis = spec["genesis"]


def build(rule):
    path = spec["rule_path"]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(rule)
    t0 = time.perf_counter()
    iface = tau_native.TauInterface(path)
    build_ms = (time.perf_counter() - t0) * 1000.0
    return iface, build_ms


def step(iface, row):
    values = {int(k): v for k, v in row.items()}
    t0 = time.perf_counter()
    out = iface.communicate_multi(rule_text=None, input_stream_values=values,
                                  apply_rules_update=False)
    ms = (time.perf_counter() - t0) * 1000.0
    flat = {}
    for k, v in out.items():
        if isinstance(k, int):
            flat[str(k)] = str(v)
            continue
        name = getattr(k, "name", str(k))
        if name.startswith("o") and name[1:].isdigit():
            flat[name[1:]] = str(v)
        elif name.isdigit():
            flat[name] = str(v)
    return flat, ms


rules = spec["rules"]
built = {}
builds = {}
for name, text in rules.items():
    iface, ms = build(text)
    built[name] = iface
    builds[name] = ms

steps = []
for name, label, row in spec["steps"]:
    out, ms = step(built[name], row)
    steps.append({"rule": name, "label": label, "ms": ms, "out": out})

# Fresh interpreters, same steps: the restart check.
fresh = []
for name, label, row in spec["steps"]:
    iface, _ = build(rules[name])
    out, ms = step(iface, row)
    fresh.append({"rule": name, "label": label, "ms": ms, "out": out})

print(spec["sentinel"] + json.dumps({"builds_ms": builds, "steps": steps, "fresh": fresh}))
sys.stdout.flush()
os._exit(0)
'''


def _parse_int(text: str) -> int:
    s = str(text).strip()
    if s.startswith("#x") or s.startswith("#X"):
        return int(s[2:], 16)
    if s.startswith("{") and ":" in s:
        s = s[1:s.index(":")].strip()
        if s.startswith("#x"):
            return int(s[2:], 16)
    return int(s, 10)


def _norm(out: dict) -> dict:
    got = {}
    for key in OUTPUTS:
        raw = out.get(str(key))
        if raw is None:
            got[str(key)] = None
        else:
            got[str(key)] = _parse_int(raw)
    return got


def run_engine():
    steps = []
    for label, row in split_cases():
        steps.append(("split", label, row))
    for label, row in rent_cases():
        steps.append(("rent", label, row))
    for label, row in allowance_cases():
        steps.append(("allowance", label, row))

    rule_path = EVIDENCE / "_rule.tau"
    spec = {
        "genesis": str(GENESIS),
        "rule_path": str(rule_path),
        "rules": RULES,
        "steps": steps,
        "sentinel": "BOUNTY01 ",
    }
    env = dict(os.environ)
    env["REPO"] = str(REPO)
    env["TAU_FORCE_TEST"] = "0"
    module_dir = env.get("TAU_MODULE_DIR") or "/tmp/tau-lang/build-Release/bindings/python/nanobind"
    if os.path.isdir(module_dir):
        env["TAU_MODULE_DIR"] = module_dir
        env["PYTHONPATH"] = module_dir + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", _CHILD, json.dumps(spec)],
        capture_output=True, text=True, env=env, timeout=600, cwd=str(REPO),
    )
    payload = None
    for line in proc.stdout.splitlines():
        if line.startswith("BOUNTY01 "):
            payload = json.loads(line[len("BOUNTY01 "):])
    if payload is None:
        raise SystemExit(
            "engine child produced no result\n"
            f"rc={proc.returncode}\nstdout:\n{proc.stdout[-4000:]}\n"
            f"stderr:\n{proc.stderr[-4000:]}"
        )
    for group in ("steps", "fresh"):
        for row in payload[group]:
            row["norm"] = _norm(row["out"])
    return payload, proc.stderr[-2000:]


def expect_amount(row, amount, dest_hex=None):
    got = row["norm"][str(200)]
    if got != amount:
        raise SystemExit(f"{row['rule']} {row['label']}: amount {got} != {amount}")
    if dest_hex is not None:
        dest = row["norm"][str(201)]
        if dest != int(dest_hex, 16):
            raise SystemExit(f"{row['rule']} {row['label']}: dest mismatch")


def check(payload):
    by = {(r["rule"], r["label"]): r for r in payload["steps"]}
    expect_amount(by[("split", "arrival_1000")], 200, CAROL)
    if by[("split", "arrival_1000")]["norm"]["202"] != 2:
        raise SystemExit("split did not name clause 2")
    if by[("split", "arrival_1000")]["norm"]["203"] != RESERVE:
        raise SystemExit("split did not reserve 4")
    expect_amount(by[("split", "arrival_101")], 20, CAROL)
    expect_amount(by[("split", "not_arrival")], 0)

    expect_amount(by[("rent", "created")], 0)
    if by[("rent", "created")]["norm"]["206"] != OPEN:
        raise SystemExit("rent wake was not the first due")
    expect_amount(by[("rent", "due_paid")], 100, DAVE)
    if by[("rent", "due_paid")]["norm"]["206"] != OPEN + WEEK:
        raise SystemExit("rent did not advance one week")
    expect_amount(by[("rent", "due_short")], 0)
    if by[("rent", "due_short")]["norm"]["206"] != OPEN + 2 * WEEK:
        raise SystemExit("short rent did not skip ahead one week")
    expect_amount(by[("rent", "refund")], 50, ALICE)
    if by[("rent", "refund")]["norm"]["206"] != 0:
        raise SystemExit("rent refund did not sleep")

    expect_amount(by[("allowance", "created")], 0)
    expect_amount(by[("allowance", "before_open")], 0)
    expect_amount(by[("allowance", "week0_40")], 40, SHOP)
    if by[("allowance", "week0_40")]["norm"]["204"] != 40:
        raise SystemExit("week 0 did not record 40")
    expect_amount(by[("allowance", "week0_70")], 0)
    expect_amount(by[("allowance", "week1_60")], 60, SHOP)
    if by[("allowance", "week1_60")]["norm"]["204"] != 60:
        raise SystemExit("week 1 did not reset the spent register")
    expect_amount(by[("allowance", "stranger")], 0)
    expect_amount(by[("allowance", "refund")], 100, ALICE)

    fresh = {(r["rule"], r["label"]): r["norm"] for r in payload["fresh"]}
    for key, row in by.items():
        if fresh[key] != row["norm"]:
            raise SystemExit(f"restart mismatch on {key}")


def composition_from(payload):
    """Apply the engine outputs. Clock debits the reserve before the
    refund step. Unused reserve returns to origin. The fee goes to the
    proposer, which is where consensus/fees.py credits a fee."""
    by = {(r["rule"], r["label"]): r for r in payload["steps"]}
    split = by[("split", "arrival_1000")]["norm"]
    pay = split["200"]
    reserve = split["203"]
    alice = 1000 - pay - reserve
    holding = pay
    # draws and the refund are the engine's amounts
    early = by[("allowance", "before_open")]["norm"]["200"]
    d40 = by[("allowance", "week0_40")]["norm"]["200"]
    d70 = by[("allowance", "week0_70")]["norm"]["200"]
    d60 = by[("allowance", "week1_60")]["norm"]["200"]
    holding -= d40 + d70 + d60
    refund = by[("allowance", "refund")]["norm"]["200"]
    if refund != holding:
        raise SystemExit(f"refund {refund} != remaining {holding}")
    reserve_after = reserve - CLOCK_FEE
    if reserve_after < 0:
        raise SystemExit("reserve exhausted before the refund")
    proposer = CLOCK_FEE
    bob = reserve_after
    alice += refund
    total = alice + d40 + d60 + bob + proposer
    return {
        "alice": alice,
        "carol_draws": d40 + d60,
        "early": early,
        "refused": d70,
        "bob_reserve_returned": bob,
        "proposer_clock_fee": proposer,
        "holding_left": holding - refund,
        "sum": total,
        "conserves_1000": total == 1000,
    }


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "rules").mkdir(exist_ok=True)
    for name, text in RULES.items():
        (EVIDENCE / "rules" / f"{name}.tau").write_text(text + "\n", encoding="utf-8")
    meters = {name: meter(text) for name, text in RULES.items()}
    collisions = stream_collisions()
    if collisions["input_overlap"]:
        raise SystemExit(f"stream collision: {collisions}")
    for name, m in meters.items():
        if m["max_width"] > 384:
            raise SystemExit(f"{name} width {m['max_width']} > 384")
        if m["bytes"] > 4096 or m["comparisons"] > 64 or m["paren_depth"] > 32:
            raise SystemExit(f"{name} over the admission meter: {m}")

    engine, stderr_tail = run_engine()
    check(engine)
    comp = composition_from(engine)
    if not comp["conserves_1000"]:
        raise SystemExit(f"composition does not conserve: {comp}")

    builds = engine["builds_ms"]
    step_ms = [row["ms"] for row in engine["steps"]]
    result = {
        "pin": PIN,
        "pin_source": "IDNI/tau-testnet Dockerfile.standalone TAU_LANG_REF on 2026-12-02",
        "tau_version_reported_by_cmake": "0.8.5",
        "evaluator": "tau_native.TauInterface, the interface server.py loads",
        "not_run": [
            "block apply through consensus/engine.py",
            "a live two-node reorg",
            "o5 screening (the clause outputs were read; the screen is specified, not executed)",
        ],
        "meters": meters,
        "streams": collisions,
        "builds_ms": builds,
        "step_ms": {
            "n": len(step_ms),
            "min": min(step_ms),
            "max": max(step_ms),
            "median": sorted(step_ms)[len(step_ms) // 2],
        },
        "steps": [
            {"rule": r["rule"], "label": r["label"], "ms": r["ms"], "norm": r["norm"]}
            for r in engine["steps"]
        ],
        "restart_matches": True,
        "composition": comp,
        "queue": queue_report(),
        "clock_fee": CLOCK_FEE,
        "stderr_tail": stderr_tail,
    }
    out = EVIDENCE / "results.json"
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "builds_ms": builds,
        "step_ms": result["step_ms"],
        "composition": comp,
        "meters": meters,
        "queue": result["queue"],
        "wrote": str(out),
    }, indent=2))


if __name__ == "__main__":
    main()
