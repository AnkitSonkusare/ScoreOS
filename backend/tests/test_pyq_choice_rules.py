"""Tests for generalized optional-choice & attemptable-marks analyzer."""
from __future__ import annotations

from types import SimpleNamespace

from app.services.pyq.choice_rules import analyze_paper_marks


def _q(qn: str, sub: str | None, marks: float):
    return SimpleNamespace(question_number=qn, sub_label=sub, marks=marks)


def test_per_group_any_two_and_any_one_matches_paper_max() -> None:
    raw = (
        "Max. Marks : 50\n"
        "1. Solve any **Two** :\n"
        "(a) First.\n3(CO1)\n(b) Second.\n3(CO1)\n(c) Third.\n3(CO1)\n"
        "Solve any **One** :\n"
        "(d) Fourth.\n4(CO1)\n(e) Fifth.\n4(CO1)\n"
        "2. Solve any **Two** :\n"
        "(a) First.\n3(CO2)\n(b) Second.\n3(CO2)\n(c) Third.\n3(CO2)\n"
        "Solve any **One** :\n"
        "(d) Fourth.\n4(CO2)\n(e) Fifth.\n4(CO2)\n"
        "3. Solve any **Two** :\n"
        "(a) First.\n3(CO3)\n(b) Second.\n3(CO3)\n(c) Third.\n3(CO3)\n"
        "Solve any **One** :\n"
        "(d) Fourth.\n4(CO3)\n(e) Fifth.\n4(CO3)\n"
        "4. Solve any **Two** :\n"
        "(a) First.\n3(CO4)\n(b) Second.\n3(CO4)\n(c) Third.\n3(CO4)\n"
        "(d) Explain in brief (any Four) : (i) a (ii) b (iii) c (iv) d (v) e\n4(CO4)\n"
        "5. Solve any **Two** :\n"
        "(a) First.\n3(CO5)\n(b) Second.\n3(CO5)\n(c) Third.\n3(CO5)\n"
        "Solve any **One** :\n"
        "(d) Fourth.\n4(CO5)\n(e) Fifth.\n4(CO5)\n"
    )
    qs = [
        _q("Q1", "(a)", 3), _q("Q1", "(b)", 3), _q("Q1", "(c)", 3), _q("Q1", "(d)", 4), _q("Q1", "(e)", 4),
        _q("Q2", "(a)", 3), _q("Q2", "(b)", 3), _q("Q2", "(c)", 3), _q("Q2", "(d)", 4), _q("Q2", "(e)", 4),
        _q("Q3", "(a)", 3), _q("Q3", "(b)", 3), _q("Q3", "(c)", 3), _q("Q3", "(d)", 4), _q("Q3", "(e)", 4),
        _q("Q4", "(a)", 3), _q("Q4", "(b)", 3), _q("Q4", "(c)", 3), _q("Q4", "(d)", 4),
        _q("Q5", "(a)", 3), _q("Q5", "(b)", 3), _q("Q5", "(c)", 3), _q("Q5", "(d)", 4), _q("Q5", "(e)", 4),
    ]
    res = analyze_paper_marks(qs, total_marks=50, raw_text=raw)
    assert res.printed_marks_sum == 81.0
    assert res.attemptable_marks == 50.0
    assert res.has_optional_choices is True
    assert res.marks_status == "with_choices"
    assert len(res.choice_rules) == 9
    assert "50M" in (res.choice_summary or "")


def test_or_alternatives_exact_incomplete_mismatch_and_unknown() -> None:
    # Standalone OR lines -> with_choices (never falsely flagged as duplicate marks!)
    qs_or = [_q("Q1", "(a)", 10), _q("Q1", "(b)", 10), _q("Q2", None, 10)]
    r_or = analyze_paper_marks(qs_or, total_marks=20, raw_text="1. (a) Explain.\nOR\n(b) Derive.\n2. Solve.")
    assert r_or.has_optional_choices is True
    assert r_or.marks_status == "with_choices"

    # Excess marks with NO choice directives -> mismatch (catches real duplicate extraction!)
    r_mis = analyze_paper_marks([_q("Q1", "(a)", 10), _q("Q1", "(b)", 10)], total_marks=10, raw_text="1. Question text.")
    assert r_mis.marks_status == "mismatch"

    # Exact match -> exact
    r_ex = analyze_paper_marks([_q("Q1", None, 25), _q("Q2", None, 25)], total_marks=50, raw_text="1. A\n2. B")
    assert r_ex.marks_status == "exact"

    # Shortfall -> incomplete
    r_inc = analyze_paper_marks([_q("Q1", None, 20)], total_marks=50, raw_text="1. A")
    assert r_inc.marks_status == "incomplete"

    # Missing total_marks -> unknown
    r_unk = analyze_paper_marks([_q("Q1", None, 20)], total_marks=None, raw_text="1. A")
    assert r_unk.marks_status == "unknown"
