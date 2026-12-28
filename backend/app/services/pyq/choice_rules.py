"""Generalized optional-choice & attemptable-marks analyzer for any exam paper.

100% deterministic and subject-agnostic — handles university papers across disciplines:
- Per-group choice lines: "1. Solve any Two:", "Attempt any 3 of 5:", "Answer any one:"
- Word numerals ("one"–"ten") and digits ("1"–"20")
- Alternative "OR" blocks between questions/sub-questions
- Header-level paper rules ("Attempt any 5 questions")
- Clearly distinguishes:
    * `exact`         — printed marks match total_marks
    * `with_choices`  — printed marks exceed total_marks because of optional choices
    * `incomplete`    — printed marks fall significantly below total_marks
    * `mismatch`      — printed marks exceed total_marks with NO choice rules detected
    * `unknown`       — paper total_marks is missing
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

MarksStatus = Literal["exact", "with_choices", "incomplete", "mismatch", "unknown"]

_WORD_TO_NUM: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}

_NUM_PAT = r"(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)"

# Standalone/leading choice directive (NOT inline "(any Four)" inside a question prompt!)
_CHOICE_DIRECTIVE_RE = re.compile(
    rf"^\s*(?:(?:Q\.?\s*)?(\d{{1,2}})\s*[\.\)]\s*)?"
    rf"(?:\*\*)?(?:solve|attempt|answer|do)\s+any\s+(?:\*\*)?{_NUM_PAT}(?:\*\*)?"
    rf"(?:\s+(?:out\s+of|of)\s+(?:\*\*)?{_NUM_PAT}(?:\*\*)?)?",
    re.IGNORECASE,
)
_ANY_CHOICE_HINT_RE = re.compile(
    rf"\b(?:solve|attempt|answer|do)\s+any\s+(?:\*\*)?{_NUM_PAT}(?:\*\*)?",
    re.IGNORECASE,
)
_OR_LINE_RE = re.compile(r"^\s*(?:\*\*)?OR(?:\*\*)?\s*$", re.IGNORECASE)
_MAIN_Q_START_RE = re.compile(r"^\s*(?:Q\.?\s*)?(\d{1,2})\s*[\.\)]\s*(.*)$", re.IGNORECASE)
_SUB_LABEL_START_RE = re.compile(r"^\s*\(([a-h])\)\s*", re.IGNORECASE)


def _to_int(raw: str | None) -> int | None:
    if not raw:
        return None
    low = raw.strip().lower()
    if low.isdigit():
        return int(low)
    return _WORD_TO_NUM.get(low)


def _norm_qnum(val: str | None) -> str:
    digits = re.sub(r"\D+", "", str(val or ""))
    return f"Q{digits}" if digits else str(val or "").strip().upper()


def _norm_sub(val: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())


def has_choice_language(text: str | None) -> bool:
    if not text:
        return False
    if _ANY_CHOICE_HINT_RE.search(text):
        return True
    for line in text.splitlines():
        if _OR_LINE_RE.match(line):
            return True
    return False


@dataclass
class PaperMarksBreakdown:
    printed_marks_sum: float = 0.0
    attemptable_marks: float | None = None
    has_optional_choices: bool = False
    marks_status: MarksStatus = "unknown"
    choice_summary: str | None = None
    choice_rules: list[str] = field(default_factory=list)
    detected_instructions: str | None = None


def _estimate_attemptable_from_raw(
    questions: list[Any],
    raw_text: str,
) -> tuple[float | None, list[str]]:
    """Matches per-group `Solve/Attempt any K` directives in raw text to extracted `(Q#, sub_label)` marks."""
    if not questions or not raw_text:
        return None, []

    # Map `(Q#, sub_letter)` -> marks
    marks_by_key: dict[tuple[str, str], float] = {}
    q_order: list[tuple[str, str]] = []
    for q in questions:
        m = getattr(q, "marks", None)
        if m is None:
            continue
        qn = _norm_qnum(getattr(q, "question_number", None))
        sl = _norm_sub(getattr(q, "sub_label", None))
        key = (qn, sl)
        if key not in marks_by_key:
            marks_by_key[key] = float(m)
            q_order.append(key)

    if not marks_by_key:
        return None, []

    # Build segments: each segment is (group_qnum, pick_count_or_None, [sub_keys])
    segments: list[tuple[str, int | None, list[tuple[str, str]]]] = []
    cur_q = ""
    cur_pick: int | None = None
    cur_keys: list[tuple[str, str]] = []

    def _flush() -> None:
        nonlocal cur_keys, cur_pick
        if cur_keys:
            segments.append((cur_q, cur_pick, list(cur_keys)))
        cur_keys = []

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Strip simple bold markers when checking directives
        plain = re.sub(r"\*+", "", line).strip()

        dm = _CHOICE_DIRECTIVE_RE.match(plain)
        if dm:
            q_tok, pick_tok, _of_tok = dm.group(1), dm.group(2), dm.group(3)
            # Ignore lines like "Solve any two of the following" inside a sub-part prompt already captured
            pick_n = _to_int(pick_tok)
            if pick_n and 1 <= pick_n <= 20:
                _flush()
                if q_tok:
                    cur_q = f"Q{int(q_tok)}"
                cur_pick = pick_n
                continue

        mq = _MAIN_Q_START_RE.match(plain)
        if mq and not _SUB_LABEL_START_RE.match(plain):
            q_num_str = f"Q{int(mq.group(1))}"
            rest = mq.group(2).strip()
            # Avoid treating decimals ("2.5 cm") or long numeric statements as question numbers
            if not re.match(r"^\d", rest):
                if q_num_str != cur_q:
                    _flush()
                    cur_q = q_num_str
                    cur_pick = None
                sm_inline = _SUB_LABEL_START_RE.match(rest)
                if sm_inline:
                    k = (cur_q, _norm_sub(sm_inline.group(1)))
                    if k in marks_by_key and k not in cur_keys:
                        cur_keys.append(k)
                elif (cur_q, "") in marks_by_key and (cur_q, "") not in cur_keys:
                    cur_keys.append((cur_q, ""))
                continue

        sm = _SUB_LABEL_START_RE.match(plain)
        if sm and cur_q:
            k = (cur_q, _norm_sub(sm.group(1)))
            if k in marks_by_key and k not in cur_keys:
                cur_keys.append(k)

    _flush()

    if not segments:
        return None, []

    seen_keys: set[tuple[str, str]] = set()
    has_active_pick = False
    total = 0.0
    rules: list[str] = []

    for grp_q, pick_n, keys in segments:
        unique_keys = [k for k in keys if k not in seen_keys]
        if not unique_keys:
            continue
        seen_keys.update(unique_keys)
        vals = [marks_by_key[k] for k in unique_keys]
        if pick_n is not None and pick_n < len(vals):
            has_active_pick = True
            # Generalized university-paper guard: if a choice directive applies to a leading
            # equal-mark option block (e.g. "Solve any 2:" [3,3,3]) followed by a separate
            # mandatory question with a different mark value ([4]), don't pull the mandatory
            # item into the choice pool.
            prefix_len = 1
            while prefix_len < len(vals) and vals[prefix_len] == vals[0]:
                prefix_len += 1
            if prefix_len >= pick_n and prefix_len < len(vals) and len(set(vals[prefix_len:])) == 1:
                choice_vals = vals[:prefix_len]
                mandatory_vals = vals[prefix_len:]
                choice_sum = sum(choice_vals[:pick_n])
                sub_sum = choice_sum + sum(mandatory_vals)
                total += sub_sum
                rules.append(f"{grp_q}: any {pick_n} of {len(choice_vals)} ({choice_sum:g}M) + {sum(mandatory_vals):g}M")
            else:
                picked = sorted(vals, reverse=True)[:pick_n]
                sub_sum = sum(picked)
                total += sub_sum
                rules.append(f"{grp_q}: any {pick_n} of {len(vals)} ({sub_sum:g}M)")
        else:
            total += sum(vals)

    if not has_active_pick:
        return None, []

    # Add any remaining active questions that weren't inside a parsed directive block (e.g. mandatory questions)
    for k in q_order:
        if k not in seen_keys:
            total += marks_by_key[k]

    return round(total, 1), rules


def analyze_paper_marks(
    questions: list[Any],
    *,
    total_marks: float | None = None,
    raw_text: str = "",
    instructions: str | None = None,
) -> PaperMarksBreakdown:
    """Computes printed vs attemptable marks and honest marks_status for ANY exam paper."""
    printed = round(sum(float(getattr(q, "marks", None) or 0.0) for q in questions), 1)
    combined_text = f"{instructions or ''}\n{raw_text or ''}"
    text_has_choice = has_choice_language(combined_text)

    attemptable, rules = _estimate_attemptable_from_raw(questions, raw_text)
    exceeds = bool(total_marks and total_marks > 0 and printed > total_marks * 1.05)

    # Also collect concise detected choice instruction line when paper.instructions was blank
    detected_inst: str | None = None
    if text_has_choice:
        directive_lines = []
        for ln in (raw_text or "").splitlines():
            clean = re.sub(r"\*+", "", ln).strip()
            if _CHOICE_DIRECTIVE_RE.match(clean):
                directive_lines.append(clean.rstrip(": "))
        if directive_lines:
            detected_inst = " · ".join(dict.fromkeys(directive_lines))[:400]

    has_choices = text_has_choice or (attemptable is not None and attemptable < printed)

    if not total_marks or total_marks <= 0:
        return PaperMarksBreakdown(
            printed_marks_sum=printed,
            attemptable_marks=attemptable,
            has_optional_choices=has_choices,
            marks_status="unknown",
            choice_summary=(
                f"Internal choices detected · ~{attemptable:g}M attemptable out of {printed:g}M printed"
                if (has_choices and attemptable is not None)
                else ("Includes optional choice questions" if has_choices else None)
            ),
            choice_rules=rules,
            detected_instructions=detected_inst,
        )

    # Exact match (no excess marks)
    if abs(printed - total_marks) <= 1.0:
        return PaperMarksBreakdown(
            printed_marks_sum=printed,
            attemptable_marks=printed,
            has_optional_choices=has_choices,
            marks_status="exact",
            choice_summary=None,
            choice_rules=rules,
            detected_instructions=detected_inst,
        )

    # Printed marks exceed total_marks
    if exceeds:
        if has_choices:
            if attemptable is not None and abs(attemptable - total_marks) <= 2.5:
                summary = f"Attemptable {attemptable:g}M matches paper max ({total_marks:g}M) · {len(rules)} choice group(s)"
            elif attemptable is not None:
                summary = f"Internal choices detected · est. {attemptable:g}M attemptable vs {total_marks:g}M max"
            else:
                summary = f"Includes optional choices ({printed:g}M printed across choices for a {total_marks:g}M paper)"
            return PaperMarksBreakdown(
                printed_marks_sum=printed,
                attemptable_marks=attemptable if attemptable is not None else total_marks,
                has_optional_choices=True,
                marks_status="with_choices",
                choice_summary=summary,
                choice_rules=rules,
                detected_instructions=detected_inst,
            )
        # No choice rules detected at all -> genuine mismatch / possible duplicate marks
        return PaperMarksBreakdown(
            printed_marks_sum=printed,
            attemptable_marks=None,
            has_optional_choices=False,
            marks_status="mismatch",
            choice_summary=f"Printed marks ({printed:g}M) exceed {total_marks:g}M with no choice rules detected — verify marks.",
            choice_rules=[],
            detected_instructions=detected_inst,
        )

    # Printed marks fall short of total_marks
    if printed < total_marks * 0.85:
        return PaperMarksBreakdown(
            printed_marks_sum=printed,
            attemptable_marks=printed,
            has_optional_choices=has_choices,
            marks_status="incomplete",
            choice_summary=f"Only {printed:g}M extracted out of {total_marks:g}M — check if a page or question was missed.",
            choice_rules=rules,
            detected_instructions=detected_inst,
        )

    return PaperMarksBreakdown(
        printed_marks_sum=printed,
        attemptable_marks=printed,
        has_optional_choices=has_choices,
        marks_status="exact",
        choice_summary=None,
        choice_rules=rules,
        detected_instructions=detected_inst,
    )
