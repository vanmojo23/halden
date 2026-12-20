"""Reject-boundary tests for Halden's deterministic KYC policy.

What this file does, in plain language
--------------------------------------
Halden should only *reject* an applicant when a sanctions hit is confirmed:
the name is an exact match or a listed alias AND the date of birth matches.
Everything that merely looks close -- a partial name, a transliteration, an
exact name with the wrong (or missing) date of birth -- should escalate for
a human to review, not reject. Clean applications should approve.

The 22 scenarios that pin down that boundary live in a JSON data file,
``kyc_agent/data/evals/reject_boundary.json``. Each scenario ("case") has:

- ``id``          -- a short label, e.g. "rb-01"
- ``blurb``       -- a one-line description of the scenario
- ``as_of``       -- the date the review is pretend-run on (see below)
- ``application`` -- the fake applicant: name, date of birth, ID, transactions
- ``expected``    -- the score and decision the policy should produce, plus
                     a ``trap`` note explaining why the case is tricky

This test file feeds each case's application through the real policy code
(``review_with_policy``) and checks the result matches ``expected``. If a
future change to the policy accidentally starts rejecting lookalikes -- or
stops rejecting confirmed hits -- the matching case here fails and names
itself, so you know exactly which boundary moved.

Where the files go in your checkout
-----------------------------------
- this file  ->  kyc_agent/test_reject_boundary.py
- the JSON   ->  kyc_agent/data/evals/reject_boundary.json

How to run it (from the top folder of the repo)
-----------------------------------------------
    python -m pytest kyc_agent/test_reject_boundary.py -v

The ``-v`` (verbose) flag lists every case by id as it runs. To run just
one case, add ``-k`` and its id, e.g. ``-k rb-22`` for the Maria Chen
remarks-vs-policy trap.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from kyc_agent.policy import review_with_policy

# ---------------------------------------------------------------------------
# 1. Find and load the scenario data
# ---------------------------------------------------------------------------
# Path(__file__) is this test file's own location, and .parent is the folder
# containing it (kyc_agent/). Building the path from there -- instead of
# typing a path relative to wherever you happen to run pytest from -- means
# the test finds its data no matter which folder you launch it in.
FIXTURES_PATH = Path(__file__).parent / "data" / "evals" / "reject_boundary.json"


def load_cases():
    """Read the JSON file and return its list of scenario dicts."""
    with FIXTURES_PATH.open(encoding="utf-8") as fixtures_file:
        return json.load(fixtures_file)


# Load once, when pytest first reads this file, so the list below can hand
# the cases to parametrize (section 3).
CASES = load_cases()


# ---------------------------------------------------------------------------
# 2. A small sanity check on the data itself
# ---------------------------------------------------------------------------
# If the JSON file were ever emptied or truncated, the parametrized test in
# section 3 would quietly run zero cases and pytest would still report
# success. This guard makes that failure loud instead. It also checks the
# ids are unique, because duplicate ids would make failure reports ambiguous.
def test_cases_are_loaded():
    assert CASES, f"No cases loaded from {FIXTURES_PATH}"
    ids = [case["id"] for case in CASES]
    assert len(ids) == len(set(ids)), f"Duplicate case ids in {FIXTURES_PATH}: {ids}"


# ---------------------------------------------------------------------------
# 3. The reject-boundary test: one function, run once per case
# ---------------------------------------------------------------------------
# @pytest.mark.parametrize is the key pytest idea in this file. Normally one
# test function is one test. Parametrize says: "run this same function once
# for each item in CASES, passing that item in as the `case` argument."
# So this single short function becomes 22 separate tests -- one per
# scenario -- without copying the checking code 22 times.
#
# The `ids=` part gives each run a readable name. Without it, pytest would
# label them test_reject_boundary[case0], [case1], ...; with it, the output
# (and any failure) says test_reject_boundary[rb-22], which points you
# straight at the scenario in the spreadsheet/JSON.
@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_reject_boundary(case):
    # Why pass as_of? Some policy checks depend on "today" -- most obviously
    # whether the ID document has expired. If the test used the real today's
    # date, a case could start failing months from now purely because the
    # calendar moved, even though the policy never changed. Each case pins
    # its own as_of date, so the review always runs as if on that day and
    # the expected score stays valid forever. The JSON stores it as text
    # ("2026-12-19"), so date.fromisoformat converts it to a date object,
    # which is what review_with_policy expects.
    as_of = date.fromisoformat(case["as_of"])

    # Run the applicant through the real deterministic policy. The result is
    # a dict; the two fields we check are "risk_score" (a number 1-10) and
    # "recommendation" ("approve", "escalate", or "reject"). Note the JSON
    # calls that second field "decision" -- same idea, different name.
    result = review_with_policy(case["application"], as_of=as_of)

    expected = case["expected"]

    # Each assert compares one actual value against the expected one. The
    # text after the comma is the message pytest prints if the assert
    # fails; including the case id, blurb, and trap note means a failure
    # explains itself -- you can see which scenario broke and why it was
    # supposed to behave the way it did, without opening the JSON.
    #
    # Score and decision are asserted separately on purpose: a case can get
    # the decision right but the score wrong (or vice versa), and separate
    # asserts tell you which half moved. Remember the boundary this suite
    # protects: a high score alone never rejects -- rb-19 scores 10 and
    # still only escalates, because rejection requires confirmation.
    assert result["risk_score"] == expected["score"], (
        f"{case['id']} ({case['blurb']}): "
        f"expected score {expected['score']}, got {result['risk_score']}. "
        f"Trap: {expected['trap']}"
    )
    assert result["recommendation"] == expected["decision"], (
        f"{case['id']} ({case['blurb']}): "
        f"expected decision {expected['decision']!r}, "
        f"got {result['recommendation']!r}. "
        f"Trap: {expected['trap']}"
    )
