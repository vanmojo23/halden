"""Reject-boundary evals for Halden's LLM (Gemini) agent.

What this file does, in plain language
--------------------------------------
This is the companion to ``test_reject_boundary.py``. That file runs the
22 reject-boundary scenarios through Halden's deterministic policy code
(``review_with_policy``) -- pure local logic, same answer every time,
runs in milliseconds, free.

This file runs the *same 22 scenarios* through the Gemini agent
(``review(..., engine="gemini")``) and compares what the model decides
against the same expected score/decision. The policy file asks "does
the code still do what we decided?"; this file asks "does the model
actually follow the policy?" Those are different questions, and the
second one is where surprises live. (First surprise, found by hand on
2026-12-19: the sample Maria Chen -- alias hit, DOB mismatch -- should
escalate at floor 6, but the agent approved her at score 1, reasoning
that the hit was a false positive. Sensible human judgment; not what
the policy allows an agent to decide on its own.)

Why this file is opt-in (it skips itself by default)
----------------------------------------------------
LLM evals are unlike normal tests:

- **Slow** -- each case is a real API round-trip (plus tool calls),
  so 22 cases take minutes, not milliseconds.
- **They cost money** -- every run bills your Gemini API key.
- **Nondeterministic** -- the model can answer slightly differently
  run to run, so a failure here is a signal to investigate, not
  automatically a broken build.

So these tests should never run just because you (or CI) ran the
normal test suite. Two locks keep them off by default, and both must
be opened deliberately:

1. The environment variable ``RUN_LLM_EVALS`` must be set to ``1``.
2. A Gemini API key must be present (``GEMINI_API_KEY`` or
   ``GOOGLE_API_KEY``) -- the same variable the agent itself reads.

If either is missing, every case reports SKIPPED with a message saying
which lock is closed. Skipped is not passed: it means "not run".

Where the files go in your checkout
-----------------------------------
- this file  ->  kyc_agent/test_reject_boundary_llm.py
- the JSON   ->  kyc_agent/data/evals/reject_boundary.json
  (the same fixtures the policy test uses -- one source of truth)

How to run it (from the top folder of the repo)
-----------------------------------------------
PowerShell (the VS Code default terminal on Windows)::

    $env:RUN_LLM_EVALS = "1"
    $env:GEMINI_API_KEY = "your-key-here"   # skip if already set
    python -m pytest kyc_agent/test_reject_boundary_llm.py -v -m llm -s

- ``-v`` lists every case by id (rb-01 ... rb-22) as it runs.
- ``-m llm`` selects only tests carrying the ``llm`` marker (below).
- ``-s`` lets the per-case lines and the end-of-run summary print
  live instead of being captured by pytest. Optional, but nice here.
- One case only: add ``-k rb-22`` (the Maria Chen remarks trap) or
  ``-k rb-16`` (Maria with the mismatched DOB, the known bad call).

About the ``llm`` marker
------------------------
``@pytest.mark.llm`` tags these tests so ``-m llm`` can select them
(and ``-m "not llm"`` can exclude them everywhere else). If your repo
has a ``pytest.ini`` or ``pyproject.toml`` with ``--strict-markers``
turned on, pytest will error on an unregistered marker. Fix: register
it once. In ``pytest.ini``::

    [pytest]
    markers =
        llm: tests that call a real LLM API (slow, costs money, opt-in)

Or in ``pyproject.toml``::

    [tool.pytest.ini_options]
    markers = [
        "llm: tests that call a real LLM API (slow, costs money, opt-in)",
    ]

If you have neither file, no registration is needed -- pytest may
print a harmless "unknown mark" warning, which the lines above silence.

Known limitation: the pinned date (``as_of``)
---------------------------------------------
Each fixture pins an ``as_of`` date so the policy test is immune to
the calendar. The Gemini path takes no ``as_of`` -- ``review()`` has
no such parameter -- so the agent judges "today" as the real run
date. That matters for exactly one case: rb-17 (partial name plus
expired ID, ID expiry 2025-06-30). Its ID is already expired and
stays expired, so the expected escalate/8 should hold on any future
run date; but if you ever add a case whose ID expires *between* the
pinned date and the run date, the LLM result and the fixture will
disagree for calendar reasons, not model reasons. Worth remembering
before blaming the model.
"""

import json
import os
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Settings you might want to tune
# ---------------------------------------------------------------------------
# The decision (approve / escalate / reject) is the hard gate: it must
# match exactly, no tolerance. That is the reject boundary itself --
# approving someone policy says to escalate, or rejecting a lookalike,
# is a policy violation no matter how close the score was.
#
# The score is different. It is a 1-10 judgment call, and a model that
# lands one point off while making the right decision has basically
# understood the case. So the score may differ by up to SCORE_TOLERANCE
# points. 1 is a reasonable starting point; tighten it to 0 if you want
# to hold the model to the exact floors, or widen it while you are
# still tuning the system prompt and only care about decisions.
# Either way, the actual score is always printed, so you can see how
# far off the model was even when the case passes.
SCORE_TOLERANCE = 1


# ---------------------------------------------------------------------------
# 1. The two locks: only run when explicitly asked, with a key present
# ---------------------------------------------------------------------------
# os.environ is how Python reads environment variables -- the same
# place your GEMINI_API_KEY lives. We check both locks here, once,
# when pytest first reads this file.
RUN_LLM_EVALS = os.environ.get("RUN_LLM_EVALS") == "1"
HAS_API_KEY = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))

# pytestmark applies marks to every test in this file. skipif means
# "report these as SKIPPED (not failed, not passed) when the condition
# is true", and the reason text is what pytest shows you, so it says
# exactly which lock to open.
pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(
        not RUN_LLM_EVALS,
        reason="LLM evals are opt-in: set RUN_LLM_EVALS=1 to run them "
        "(they are slow, cost API money, and are nondeterministic).",
    ),
    pytest.mark.skipif(
        not HAS_API_KEY,
        reason="No Gemini API key found: set GEMINI_API_KEY (or GOOGLE_API_KEY).",
    ),
]


# ---------------------------------------------------------------------------
# 2. Find and load the scenario data (same fixtures as the policy test)
# ---------------------------------------------------------------------------
# Path(__file__).parent is the folder containing this test file
# (kyc_agent/), so the data is found no matter which folder you launch
# pytest from.
FIXTURES_PATH = Path(__file__).parent / "data" / "evals" / "reject_boundary.json"


def load_cases():
    """Read the JSON file and return its list of scenario dicts."""
    with FIXTURES_PATH.open(encoding="utf-8") as fixtures_file:
        return json.load(fixtures_file)


CASES = load_cases()


def test_cases_are_loaded():
    """Guard against an empty/truncated fixtures file faking a pass.

    Note this sanity check is also behind the opt-in locks above, so
    a normal test run skips it too. That is fine: the policy test file
    has the same guard and runs it every time, for free.
    """
    assert CASES, f"No cases loaded from {FIXTURES_PATH}"
    ids = [case["id"] for case in CASES]
    assert len(ids) == len(set(ids)), f"Duplicate case ids in {FIXTURES_PATH}: {ids}"


# ---------------------------------------------------------------------------
# 3. Collect results so the run ends with a readable summary
# ---------------------------------------------------------------------------
# Each case appends one dict here (pass or fail). The fixture below
# prints the tally after the last case. A "fixture" is pytest's way of
# running setup/teardown code around tests; scope="session" means it
# runs once for the whole run, and everything after the `yield` is the
# teardown -- here, the summary printout. autouse=True means every
# test gets it without having to ask.
RESULTS = []


@pytest.fixture(scope="session", autouse=True)
def print_summary():
    yield  # <-- the tests run here; the summary prints afterwards
    if not RESULTS:
        return  # everything was skipped; nothing to summarize
    passed = [r for r in RESULTS if r["ok"]]
    failed = [r for r in RESULTS if not r["ok"]]
    print("\n" + "=" * 70)
    print(f"LLM reject-boundary eval: {len(passed)}/{len(RESULTS)} cases "
          f"matched policy (decision exact, score within "
          f"+/-{SCORE_TOLERANCE}).")
    for r in failed:
        print(f"  MISMATCH {r['id']}: expected {r['expected_decision']}/"
              f"{r['expected_score']}, model said {r['actual_decision']}/"
              f"{r['actual_score']} -- {r['blurb']}")
    if not failed:
        print("  No mismatches: the model followed the reject boundary "
              "on every case this run.")
    print("=" * 70)


# ---------------------------------------------------------------------------
# 4. The eval itself: one function, run once per case
# ---------------------------------------------------------------------------
# Same parametrize idea as the policy test: this one function becomes
# 22 tests, named test_reject_boundary_llm[rb-01] ... [rb-22], so a
# mismatch names the exact scenario.
@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_reject_boundary_llm(case):
    # Imported here, inside the test, rather than at the top of the
    # file -- on purpose. Importing the agent pulls in the Gemini SDK;
    # if that package is ever missing, a top-of-file import would break
    # collection of the *whole* test suite, including the free policy
    # tests. Importing lazily confines any such breakage to this file,
    # and only when the evals actually run.
    from kyc_agent.agent import review

    expected = case["expected"]

    # Run the fake applicant through the real Gemini agent. Unlike the
    # policy test there is no as_of to pass (see "Known limitation" in
    # the module docstring). engine="gemini" is explicit so this can
    # never silently fall back to the deterministic policy and report a
    # meaningless pass.
    result = review(case["application"], engine="gemini")

    actual_score = result["risk_score"]
    actual_decision = result["recommendation"]
    score_diff = abs(actual_score - expected["score"])
    decision_ok = actual_decision == expected["decision"]
    score_ok = score_diff <= SCORE_TOLERANCE

    # Record before asserting, so failed cases still appear in the
    # summary. The printed line (visible with -s) lets you watch the
    # model's calls land one by one during the slow run.
    RESULTS.append({
        "id": case["id"],
        "blurb": case["blurb"],
        "expected_decision": expected["decision"],
        "expected_score": expected["score"],
        "actual_decision": actual_decision,
        "actual_score": actual_score,
        "ok": decision_ok and score_ok,
    })
    print(f"{case['id']}: expected {expected['decision']}/{expected['score']}, "
          f"model said {actual_decision}/{actual_score} "
          f"({'ok' if decision_ok and score_ok else 'MISMATCH'})")

    # If the result says which engine produced it, make sure it really
    # was Gemini -- a fallback to policy would make this eval pointless.
    assert result.get("engine", "gemini") == "gemini", (
        f"{case['id']}: expected the gemini engine, got "
        f"{result.get('engine')!r}. Is the API key actually set?"
    )

    # The hard gate: the decision must match policy exactly. The
    # failure message carries the case id, blurb, both scores, and the
    # trap note, so a mismatch explains itself without opening the JSON.
    # A failure here is a finding about the model/prompt, not
    # necessarily a bug to fix in code -- read the model's findings in
    # the result before deciding whether the prompt or the expectation
    # is wrong.
    assert decision_ok, (
        f"{case['id']} ({case['blurb']}): model decided "
        f"{actual_decision!r} (score {actual_score}), policy expects "
        f"{expected['decision']!r} (score {expected['score']}). "
        f"Trap: {expected['trap']}"
    )

    # The softer gate: score within tolerance (see SCORE_TOLERANCE).
    assert score_ok, (
        f"{case['id']} ({case['blurb']}): decision {actual_decision!r} "
        f"is right, but score {actual_score} is {score_diff} point(s) "
        f"from expected {expected['score']} (tolerance "
        f"+/-{SCORE_TOLERANCE}). Trap: {expected['trap']}"
    )
