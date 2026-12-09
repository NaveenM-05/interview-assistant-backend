"""Hidden test cases for a generated DSA question.

The questions in the live interview are written by an LLM, so their test cases
have to be generated too.  An LLM can get an expected output wrong, so every
suite is checked before it is used:

  1. The LLM writes a function signature, a reference solution and ~10 test
     cases (normal, edge and larger inputs).
  2. The reference solution is executed on every test case (code_runner.py).
  3. Test cases where the reference solution disagrees with the stated
     expected output are dropped.  If fewer than MIN_TESTS survive, or the
     problem has no single correct output, the suite is marked "unavailable"
     and the interview is scored without tests.

The first VISIBLE_TESTS surviving cases are shown to the candidate as examples;
the rest stay hidden.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

import code_runner

MIN_TESTS = 4
VISIBLE_TESTS = 3
MAX_TESTS = 12
ARG_KINDS = {"any", "linked_list", "tree"}
COMPARE_MODES = {"exact", "unordered", "float"}

PROMPT = """You write automated test cases for a coding interview question.

Question:
\"\"\"{question}\"\"\"

Reference approach (for you only):
\"\"\"{solution}\"\"\"

Design ONE Python function that solves the question, and test cases for it.
Rules:
- function_name: a short snake_case name that fits the question.
- params: the parameter names, in order, matching the inputs the question describes.
- Every argument and every expected output must be plain JSON (numbers, strings, booleans, null, lists, objects).
- Linked lists are written as a JSON list of values (use arg_types "linked_list"); binary trees as a level-order
  list with null for missing children (arg_types "tree").  Use "any" for everything else.
  Use return_type "linked_list" or "tree" when the function returns one.
- compare: "exact" normally; "unordered" if the answer is a list whose order does not matter;
  "float" if the answer is a floating-point number.
- single_correct_output: false if several different outputs are valid for the same input (for example
  "return any valid path") and they cannot be compared with the compare modes above.
- tests: 10 cases: 3 simple examples, 4 edge cases (empty or minimal input, duplicates, negatives,
  boundaries), and 3 larger inputs (at most 200 elements each).  Work out each expected output carefully.
- reference_solution: complete, correct Python 3 code that defines function_name, standard library only,
  no input() or print().

Return ONLY this JSON object:
{{
  "function_name": "string",
  "params": ["string"],
  "arg_types": ["any"],
  "return_type": "any",
  "compare": "exact",
  "single_correct_output": true,
  "reference_solution": "string",
  "tests": [{{"args": [], "expected": null}}]
}}
"""


def _default_llm(prompt: str) -> dict:
    from llm_parser import FAST_MODELS, _generate_json  # imported lazily: needs google-genai and an API key

    return _generate_json(prompt, models_list=FAST_MODELS)


def _clean_name(name: str) -> str:
    name = re.sub(r"\W", "_", (name or "").strip())
    if not name or name[0].isdigit():
        return "solve"
    return name


def normalise_spec(raw: dict) -> dict:
    """Make the LLM output safe to use (types, limits, known option values)."""
    params = [str(p) for p in (raw.get("params") or []) if str(p).strip()]
    tests = []
    for t in (raw.get("tests") or [])[:MAX_TESTS]:
        if isinstance(t, dict) and isinstance(t.get("args"), list) and "expected" in t:
            tests.append({"args": t["args"], "expected": t["expected"]})
    arg_types = [a if a in ARG_KINDS else "any" for a in (raw.get("arg_types") or [])]
    arg_types += ["any"] * max(0, len(params) - len(arg_types))
    ret = raw.get("return_type") if raw.get("return_type") in ARG_KINDS else "any"
    compare = raw.get("compare") if raw.get("compare") in COMPARE_MODES else "exact"
    return {
        "function_name": _clean_name(raw.get("function_name")),
        "params": params,
        "arg_types": arg_types,
        "return_type": ret,
        "compare": compare,
        "single_correct_output": raw.get("single_correct_output", True) is not False,
        "reference_solution": str(raw.get("reference_solution") or ""),
        "tests": tests,
    }


def signature(spec: dict) -> str:
    return f"def {spec['function_name']}({', '.join(spec.get('params') or [])}):"


def verify_spec(spec: dict) -> dict:
    """Keep only test cases the reference solution passes; decide the suite status.

    Returns the spec with ``status`` ("ready" or "unavailable"), ``reason``,
    ``generated`` and ``kept`` counts, and ``hidden`` flags on the tests.
    """
    out = dict(spec)
    out["generated"] = len(spec["tests"])
    if not spec["single_correct_output"]:
        return {**out, "status": "unavailable", "reason": "This question has more than one correct output.",
                "tests": [], "kept": 0}
    if not spec["tests"] or not spec["reference_solution"].strip():
        return {**out, "status": "unavailable", "reason": "No test cases were generated.", "tests": [], "kept": 0}

    report = code_runner.run_tests(spec["reference_solution"], spec, reveal_hidden=True)
    if report["status"] == "compile_error":
        return {**out, "status": "unavailable", "reason": f"Reference solution failed: {report['error']}",
                "tests": [], "kept": 0}
    kept = [t for t, r in zip(spec["tests"], report["results"]) if r["passed"]]
    for i, t in enumerate(kept):
        t["hidden"] = i >= VISIBLE_TESTS
    out["tests"] = kept
    out["kept"] = len(kept)
    if len(kept) < MIN_TESTS:
        return {**out, "status": "unavailable",
                "reason": f"Only {len(kept)} of {out['generated']} generated cases could be verified."}
    return {**out, "status": "ready", "reason": None}


def build_suite(question: str, solution_text: str, llm: Optional[Callable[[str], dict]] = None) -> dict:
    """Generate and verify a test suite. Never raises; failures give status "unavailable"."""
    try:
        raw = (llm or _default_llm)(PROMPT.format(question=question, solution=solution_text))
        if not isinstance(raw, dict):
            raise ValueError("the model did not return a JSON object")
        return verify_spec(normalise_spec(raw))
    except Exception as err:  # noqa: BLE001
        return {"status": "unavailable", "reason": f"Test generation failed: {err}", "tests": [],
                "function_name": None, "params": [], "generated": 0, "kept": 0}


def public_view(suite: Optional[dict], status: str) -> dict:
    """What the frontend may see: signature and visible examples, never hidden cases or the reference."""
    if not suite or status != "ready":
        return {"status": status, "reason": (suite or {}).get("reason"), "signature": None,
                "function_name": None, "examples": [], "hidden_count": 0, "total": 0}
    tests = suite.get("tests") or []
    return {
        "status": "ready",
        "reason": None,
        "function_name": suite["function_name"],
        "signature": signature(suite),
        "params": suite.get("params") or [],
        "examples": [{"args": t["args"], "expected": t["expected"]} for t in tests if not t.get("hidden")],
        "hidden_count": sum(1 for t in tests if t.get("hidden")),
        "total": len(tests),
        "notes": _notes(suite),
    }


def _notes(suite: dict) -> list[str]:
    notes = []
    if "linked_list" in (suite.get("arg_types") or []) or suite.get("return_type") == "linked_list":
        notes.append("Linked lists use ListNode(val, next); it is already defined for you.")
    if "tree" in (suite.get("arg_types") or []) or suite.get("return_type") == "tree":
        notes.append("Trees use TreeNode(val, left, right); it is already defined for you.")
    if suite.get("compare") == "unordered":
        notes.append("The order of the returned list does not matter.")
    return notes
