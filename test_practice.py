"""Offline tests for hidden tests, grounded scoring and the progress dashboard.

No API key and no database needed:
    python -m pytest test_practice.py -q
"""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import code_runner
import grounded_eval as ge
import progress_service
import hidden_tests

LOGIN_CODE = '''
def accept_login(target: str, typed: str) -> bool:
    if len(target) != len(typed):
        return False
    mismatches = 0
    for t, u in zip(target, typed):
        if t == u:
            continue
        if t.isalpha() and t.lower() == u.lower():
            mismatches += 1
            if mismatches > 2:
                return False
        else:
            return False
    return True
'''

SUITE = {
    "function_name": "accept_login", "params": ["target", "typed"], "arg_types": ["any", "any"],
    "return_type": "any", "compare": "exact",
    "tests": [
        {"args": ["Password123", "PassWord123"], "expected": True, "hidden": False},
        {"args": ["Password123", "pASSword123"], "expected": False, "hidden": False},
        {"args": ["abc", "abcd"], "expected": False, "hidden": False},
        {"args": ["a1b2", "A1B2"], "expected": True, "hidden": True},
        {"args": ["a1b2", "A1b3"], "expected": False, "hidden": True},
        {"args": ["", ""], "expected": True, "hidden": True},
    ],
}

SESSION = SimpleNamespace(
    generated_question="Lenient login: accept a typed password that differs only in the case of at most two letters.",
    optimal_paradigm="Linear Scan", optimal_time="O(N)", optimal_space="O(1)",
    optimal_solution_text="Compare character by character, counting case-only differences.",
)


# ------------------------------------------------------------------ code runner
def test_correct_code_passes_all_tests():
    r = code_runner.run_tests(LOGIN_CODE, SUITE)
    assert r["status"] == "ok" and r["passed"] == r["total"] == 6
    assert r["hidden_passed"] == r["hidden_total"] == 3


def test_hidden_test_details_are_not_revealed():
    r = code_runner.run_tests("def f(a, b):\n    return True\n", SUITE)
    hidden = [x for x in r["results"] if x["hidden"]]
    assert hidden and all("expected" not in x and "args" not in x for x in hidden)
    assert r["passed"] == 3  # wrong for 3 of 6


def test_starter_code_is_not_run():
    r = code_runner.run_tests("# Strings (Medium)\ndef solve():\n    # write here\n    pass\n", SUITE)
    assert r["status"] == "no_code" and r["passed"] == 0


def test_syntax_error_and_missing_function():
    assert code_runner.run_tests("def accept_login(a, b)\n    return 1", SUITE)["status"] == "compile_error"
    r = code_runner.run_tests("x = 1\n", SUITE)
    assert r["status"] == "compile_error" and "accept_login" in r["error"]


def test_solution_class_and_other_names_are_found():
    code = "class Solution:\n    def acceptLogin(self, a, b):\n        return a == b\n"
    r = code_runner.run_tests(code, SUITE)
    assert r["function_used"] == "Solution.acceptLogin"


def test_sandbox_blocks_files_imports_and_secrets(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-leak")
    assert code_runner.run_tests("import os\ndef accept_login(a, b): return 1", SUITE)["status"] == "compile_error"
    r = code_runner.run_tests("def accept_login(a, b):\n    return open('x.txt').read()\n", SUITE)
    assert "not allowed" in r["results"][0]["error"]
    leak = "import sys\ndef accept_login(a, b):\n    m = sys.modules.get('os')\n    return m.environ.get('GEMINI_API_KEY') if m else None\n"
    r = code_runner.run_tests(leak, SUITE)
    assert r["results"][0]["got"] is None


def test_infinite_loop_times_out():
    r = code_runner.run_tests("def accept_login(a, b):\n    while True:\n        pass\n", SUITE, timeout_s=2)
    assert r["status"] == "timeout" and r["passed"] == 0


def test_linked_list_and_tree_arguments():
    ll = {"function_name": "reverse_list", "arg_types": ["linked_list"], "return_type": "linked_list",
          "tests": [{"args": [[1, 2, 3]], "expected": [3, 2, 1]}, {"args": [[]], "expected": []}]}
    code = "def reverse_list(head):\n    prev = None\n    while head:\n        head.next, prev, head = prev, head, head.next\n    return prev\n"
    assert code_runner.run_tests(code, ll)["passed"] == 2
    tree = {"function_name": "max_depth", "arg_types": ["tree"],
            "tests": [{"args": [[3, 9, 20, None, None, 15, 7]], "expected": 3}, {"args": [[]], "expected": 0}]}
    code = "def max_depth(root):\n    return 0 if not root else 1 + max(max_depth(root.left), max_depth(root.right))\n"
    assert code_runner.run_tests(code, tree)["passed"] == 2


def test_compare_modes():
    assert code_runner.outputs_match([[1, 2], [3]], [[3], [2, 1]], "unordered")
    assert not code_runner.outputs_match([[1, 2], [3]], [[3], [2, 1]], "exact")
    assert code_runner.outputs_match(0.1 + 0.2, 0.3, "float")
    assert code_runner.outputs_match((1, 2), [1, 2])


# ------------------------------------------------------------------ test generation
def _raw_spec(**over):
    raw = {
        "function_name": "accept login!", "params": ["target", "typed"], "compare": "weird",
        "reference_solution": LOGIN_CODE.replace("accept_login", "accept_login_"),
        "tests": [{"args": t["args"], "expected": t["expected"]} for t in SUITE["tests"]]
                 + [{"args": ["ab", "AB"], "expected": False}],  # wrong: the reference returns True
    }
    raw.update(over)
    return raw


def test_wrong_expected_outputs_are_dropped():
    suite = hidden_tests.build_suite("q", "s", llm=lambda prompt: _raw_spec())
    assert suite["status"] == "ready"
    assert suite["function_name"] == "accept_login_" and suite["compare"] == "exact"
    assert suite["generated"] == 7 and suite["kept"] == 6
    assert [t["hidden"] for t in suite["tests"]] == [False] * 3 + [True] * 3


def test_unusable_suites_are_marked_unavailable():
    bad_ref = hidden_tests.build_suite("q", "s", llm=lambda p: _raw_spec(reference_solution="def x(:"))
    assert bad_ref["status"] == "unavailable"
    multi = hidden_tests.build_suite("q", "s", llm=lambda p: _raw_spec(single_correct_output=False))
    assert multi["status"] == "unavailable"

    def boom(prompt):
        raise RuntimeError("quota")
    assert hidden_tests.build_suite("q", "s", llm=boom)["status"] == "unavailable"


def test_public_view_hides_reference_and_hidden_cases():
    suite = hidden_tests.build_suite("q", "s", llm=lambda prompt: _raw_spec())
    view = hidden_tests.public_view(suite, "ready")
    assert view["signature"] == "def accept_login_(target, typed):"
    assert len(view["examples"]) == 3 and view["hidden_count"] == 3
    assert "reference_solution" not in str(view)


# ------------------------------------------------------------------ grounded scoring (DSA)
GOOD_ANSWER = ("I compare the two strings character by character. If the lengths differ I return false. "
               "I count case mismatches and return false above two. It is O of n time and O of 1 space.")
TWO_SUM_ANSWER = "I use a hash map to store each number and look up target minus the number. That is O(n) time and O(n) space."


def chat(*answers):
    return [{"role": "user", "content": a, "code": ""} for a in answers]


def metrics(**over):
    m = {"llm_ok": True,
         "explained_paradigm": "linear scan", "paradigm_evidence": "compare the two strings character by character",
         "explained_time": "O(n)", "time_evidence": "O of n time",
         "explained_space": "O(1)", "space_evidence": "O of 1 space",
         "code_paradigm": "linear scan", "code_time": "O(n)", "code_space": "O(1)",
         "explanation_matches_code": True, "mismatch_reason": None}
    m.update(over)
    return m


def full_report():
    return code_runner.run_tests(LOGIN_CODE, SUITE)


def test_matching_explanation_and_passing_code_score_full_marks():
    r = ge.score_dsa(metrics(), SESSION, chat(GOOD_ANSWER), LOGIN_CODE, full_report())
    assert r["score"] == 1.0 and r["consistency"]["value"] == "yes"
    assert r["paradigm_correct"] and r["time_complexity_correct"] and r["space_complexity_correct"]


def test_two_sum_explanation_with_login_code_is_capped():
    """The demo bug: explanation of another problem used to get 100%."""
    m = metrics(explained_paradigm="hash map", paradigm_evidence="I use a hash map",
                explained_time="O(n)", time_evidence="That is O(n) time",
                explained_space="O(n)", space_evidence="O(n) space",
                explanation_matches_code=False,
                mismatch_reason="The explanation describes Two Sum, but the code checks a login string.")
    r = ge.score_dsa(m, SESSION, chat(TWO_SUM_ANSWER), LOGIN_CODE, full_report())
    assert r["consistency"]["value"] == "no" and r["capped"]
    assert r["score"] <= ge.CONSISTENCY_CAP
    notes = " ".join(ge.dsa_notes(r, full_report()))
    assert "capped at 50%" in notes and "Two Sum" in notes


def test_claims_without_a_real_quote_earn_nothing():
    m = metrics(paradigm_evidence="I would use a sliding window", time_evidence="linear time overall",
                space_evidence="constant extra memory")
    r = ge.score_dsa(m, SESSION, chat("I just wrote the code, it works."), LOGIN_CODE, full_report())
    assert all(c["status"] == "not_grounded" for c in r["claims"].values())
    assert r["consistency"]["value"] == "unknown"
    assert r["score"] == 0.4  # tests only


def test_claimed_complexity_better_than_code_is_a_mismatch():
    m = metrics(code_time="O(n^2)")
    r = ge.score_dsa(m, SESSION, chat(GOOD_ANSWER), LOGIN_CODE, full_report())
    assert r["consistency"]["value"] == "no" and "O(n^2)" in r["consistency"]["reason"]


def test_no_tests_reweights_and_llm_failure_scores_tests_only():
    r = ge.score_dsa(metrics(), SESSION, chat(GOOD_ANSWER), LOGIN_CODE, None)
    assert "tests" not in r["weights"] and r["score"] == 1.0
    r = ge.score_dsa({"llm_ok": False}, SESSION, chat(GOOD_ANSWER), LOGIN_CODE, full_report())
    assert r["score"] == 1.0 and list(r["weights"]) == ["tests"]
    assert "could not be analysed" in " ".join(ge.dsa_notes(r, full_report()))


def test_suboptimal_time_gets_partial_credit():
    m = metrics(explained_time="O(n^2)", time_evidence="O of n squared")
    r = ge.score_dsa(m, SESSION, chat("Nested loops, so O of n squared"), LOGIN_CODE, full_report())
    assert r["claims"]["time"]["status"] == "worse"
    assert abs(r["parts"]["time"]["credit"] - 1 / 3) < 1e-9


def test_extract_dsa_uses_only_spoken_answers():
    seen = {}

    async def fake_llm(prompt):
        seen["prompt"] = prompt
        return metrics()

    history = chat(GOOD_ANSWER) + [{"role": "ai", "content": "What about space?"}]
    out = asyncio.run(ge.extract_dsa(SESSION, history, LOGIN_CODE, "6 of 6 passed", llm=fake_llm))
    assert out["llm_ok"] and "1. I compare" in seen["prompt"] and "What about space" not in seen["prompt"]

    async def failing(prompt):
        raise RuntimeError("down")
    assert asyncio.run(ge.extract_dsa(SESSION, history, LOGIN_CODE, llm=failing)) == {"llm_ok": False}


# ------------------------------------------------------------------ grounded scoring (STAR)
STORY = ("Last spring our team's release was slipping. I was responsible for the payments module. "
         "I split the work into daily tasks and paired with a junior developer every morning. "
         "We shipped two days early and cut payment errors by 30 percent.")


def test_star_uses_paper_weights_and_grounding():
    m = {"llm_ok": True,
         "situation": {"present": True, "evidence": "our team's release was slipping"},
         "task": {"present": True, "evidence": "I was responsible for the payments module"},
         "action": {"present": True, "evidence": "I split the work into daily tasks"},
         "result": {"present": True, "evidence": "we won an award"}}  # not in the story
    r = ge.score_star(m, chat(STORY))
    assert r["S"] and r["T"] and r["A"] and not r["R"]
    assert r["score"] == 0.70 and r["missing_components"] == ["R"]
    assert r["components"]["result"]["status"] == "not_grounded"


# ------------------------------------------------------------------ progress
def _event(kind, topic, score, day, **extra):
    return {"kind": kind, "topic": topic, "score": score, "interview_type": "DSA",
            "created_at": datetime(2026, 12, 1) + timedelta(days=day), **extra}


def test_progress_summary_and_trend():
    interviews = [_event("interview", "Strings", s, d, tests_passed=p, tests_total=10)
                  for d, (s, p) in enumerate([(0.4, 4), (0.5, 5), (0.8, 8), (0.9, 9)])]
    p = progress_service.build_progress("u", interviews, [], gated_topics=[], threshold=0.7)
    row = p["topics"][0]
    assert row["interviews"] == 4 and row["latest"] == 0.9 and row["best"] == 0.9
    assert row["trend"] == 0.4  # (0.8+0.9)/2 - (0.4+0.5)/2
    assert p["totals"]["tests_pass_rate"] == 0.65
    assert [e["score"] for e in p["timeline"]] == [0.4, 0.5, 0.8, 0.9]


def test_next_step_priorities():
    gated = ["Arrays & Hashing", "Stack"]
    # nothing yet -> warm-up for the first topic (gated)
    p = progress_service.build_progress("u", [], [], gated, 0.7)
    assert p["next_step"]["action"] == "warmup" and p["next_step"]["topic"] == "Arrays & Hashing"
    # warm-up below threshold -> keep warming up
    w = [_event("warmup", "Stack", 0.5, 0)]
    assert progress_service.build_progress("u", [], w, gated, 0.7)["next_step"]["topic"] == "Stack"
    # warm-up passed, no interview -> take the interview
    w = [_event("warmup", "Stack", 0.8, 0)]
    step = progress_service.build_progress("u", [], w, gated, 0.7)["next_step"]
    assert step == {**step, "action": "interview", "topic": "Stack"}
    # weak interview beats everything
    i = [_event("interview", "Greedy", 0.3, 1)]
    step = progress_service.build_progress("u", i, w, gated, 0.7)["next_step"]
    assert step["topic"] == "Greedy" and "30%" in step["reason"]


# The behavioral test run on 10 Dec: a purpose clause was accepted as the Result (score 100%).
FIRST = ("Last month during our final year project, our research paper's camera ready deadline was coming up "
         "and at the same time we had to add a new feature to our app and fix a bug where the voice assistant "
         "read out symbols. I was responsible for handling both the paper and the app. I just worked really hard, "
         "managed my time well and tried my best to get everything done. In the end everyone was happy with how it turned out.")
SECOND = ("I was responsible for both i e listed every task with its deadline and impact did the paper first because "
          "its deadline was fixed fixed the speech work next by writing a function that converts text into clean "
          "spoken sentences and kept the new feature in a separate branch so the main appstate stable over all it went fine")


def _star(**parts):
    base = {"llm_ok": True,
            "situation": {"present": True, "evidence": "our research paper's camera ready deadline was coming up"},
            "task": {"present": True, "evidence": "I was responsible for handling both the paper and the app"}}
    base.update(parts)
    return base


def test_purpose_clause_is_not_a_result():
    m = _star(action={"present": True, "evidence": "listed every task with its deadline and impact did the paper first"},
              result={"present": True, "evidence": "so the main appstate stable"})
    r = ge.score_star(m, chat(FIRST, SECOND))
    assert r["components"]["result"]["status"] == "too_vague"
    assert r["score"] == 0.70 and r["missing_components"] == ["R"]
    assert "too vague" in " ".join(ge.star_notes(r))


def test_vague_action_and_vague_result_score_30():
    m = _star(action={"present": True, "evidence": "I just worked really hard, managed my time well and tried my best"},
              result={"present": True, "evidence": "everyone was happy with how it turned out"})
    r = ge.score_star(m, chat(FIRST))
    assert r["components"]["action"]["status"] == "too_vague"
    assert r["score"] == 0.30 and r["missing_components"] == ["A", "R"]


def test_result_reusing_action_words_is_rejected():
    m = _star(action={"present": True, "evidence": "fixed the speech work next by writing a function"},
              result={"present": True, "evidence": "fixed the speech work next"})
    r = ge.score_star(m, chat(FIRST, SECOND))
    assert r["components"]["result"]["status"] == "reused" and not r["R"]


def test_specific_result_still_counts():
    story = STORY
    m = _star(situation={"present": True, "evidence": "our team's release was slipping"},
              task={"present": True, "evidence": "I was responsible for the payments module"},
              action={"present": True, "evidence": "I split the work into daily tasks"},
              result={"present": True, "evidence": "We shipped two days early and cut payment errors by 30 percent"})
    assert ge.score_star(m, chat(story))["score"] == 1.0


# ------------------------------------------------------------------ other editor languages
import shutil

import pytest

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")

LOGIN_JS = """function acceptLogin(target, typed) {
  if (target.length !== typed.length) return false;
  let mismatches = 0;
  for (let i = 0; i < target.length; i++) {
    const t = target[i], u = typed[i];
    if (t === u) continue;
    if (/[a-z]/i.test(t) && t.toLowerCase() === u.toLowerCase()) {
      if (++mismatches > 2) return false;
    } else return false;
  }
  return true;
}"""


@needs_node
def test_javascript_solution_passes_and_is_sandboxed():
    r = code_runner.run_tests(LOGIN_JS, SUITE, language="javascript")
    assert r["status"] == "ok" and r["passed"] == 6 and r["function_used"] == "acceptLogin"
    r = code_runner.run_tests("function acceptLogin(a, b) { return require('fs'); }", SUITE, language="javascript")
    assert "require is not defined" in r["results"][0]["error"]
    r = code_runner.run_tests("class Solution { acceptLogin(a, b) { return a === b; } }", SUITE, language="js")
    assert r["function_used"] == "Solution.acceptLogin" and r["passed"] == 4


@needs_node
def test_javascript_infinite_loop_is_stopped():
    r = code_runner.run_tests("function acceptLogin(a, b) { while (true) {} }", SUITE, language="javascript")
    assert r["passed"] == 0 and r["status"] in ("ok", "timeout")


def test_java_and_cpp_are_not_run_but_explained():
    r = code_runner.run_tests("class Solution { boolean acceptLogin(String a, String b) { return true; } }",
                              SUITE, language="java")
    assert r["status"] == "unsupported"
    g = ge.score_dsa(metrics(), SESSION, chat(GOOD_ANSWER), "class Solution {}", r)
    assert "tests" not in g["weights"] and g["score"] == 1.0
    assert "only run for Python and JavaScript" in " ".join(ge.dsa_notes(g, r))


def test_starter_code_detection_per_language():
    assert code_runner.is_starter_code("function acceptLogin(target, typed) {\n  // Write your solution here\n}\n", "javascript")
    assert code_runner.is_starter_code("class Solution {\n    // Write a method here\n}\n", "java")
    assert code_runner.is_starter_code("#include <bits/stdc++.h>\nusing namespace std;\n// here\n", "cpp")
    assert not code_runner.is_starter_code(LOGIN_JS, "javascript")


# The behavioral test run on 10 Dec (2): the Task quote was copied from the Situation (score 100%).
DEP_STORY = ("last semester college team was building an interview practice on the front and needed a new scoring "
             "API from the back canteen before a demo on November 20 the back in team was busy fixing database box "
             "and plan to start the API only after the demo I set up a short call with the lead Road down the exact "
             "request and response format when did and build the front and against the mock version of the apsu we "
             "were in blocked I also offer to write the API test myself with save them about a day of work in and the "
             "API was ready 3 days before the demo the integration took only one afternoon and he presented on time "
             "with nose scoring bugs")


def test_task_copied_from_situation_is_rejected():
    m = {"llm_ok": True,
         "situation": {"present": True, "evidence": "college team was building an interview practice on the front and "
                                                    "needed a new scoring API from the back canteen before a demo on November 20"},
         "task": {"present": True, "evidence": "needed a new scoring API from the back canteen before a demo on November 20"},
         "action": {"present": True, "evidence": "I set up a short call with the lead Road down the exact request and response format"},
         "result": {"present": True, "evidence": "the API was ready 3 days before the demo"}}
    r = ge.score_star(m, chat(DEP_STORY))
    assert r["components"]["task"]["status"] in ("reused", "too_vague")
    assert r["score"] == 0.85 and r["missing_components"] == ["T"]


def test_task_needs_first_person_ownership():
    m = _star(task={"present": True, "evidence": "the frontend needed the API before the demo"},
              action={"present": True, "evidence": "listed every task with its deadline and impact did the paper first"},
              result={"present": True, "evidence": "the paper was submitted two days early"})
    story = FIRST + " " + SECOND + " the frontend needed the API before the demo. the paper was submitted two days early"
    r = ge.score_star(m, chat(story))
    assert r["components"]["task"]["status"] == "too_vague"
    assert "personally" in " ".join(ge.star_notes(r))
