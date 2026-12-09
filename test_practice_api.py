"""End-to-end test of the new endpoints and the grounded final evaluation.

Uses a temporary SQLite database and fake LLM calls, so no API key, network or
PostgreSQL is needed:
    python -m pytest test_practice_api.py -q
"""
import importlib
import os
import sys
import types

import pytest

from test_practice import GOOD_ANSWER, LOGIN_CODE, SUITE, TWO_SUM_ANSWER, metrics


def _stub_google_genai():
    """Only when google-genai isn't installed (llm_parser imports it at start-up)."""
    try:
        importlib.import_module("google.genai")
        return
    except ImportError:
        pass
    google = sys.modules.setdefault("google", types.ModuleType("google"))
    genai = types.ModuleType("google.genai")
    genai.Client = lambda **kw: types.SimpleNamespace()
    genai.types = types.SimpleNamespace(GenerateContentConfig=lambda **kw: None)
    google.genai = genai
    sys.modules["google.genai"] = genai
    sys.modules["google.genai.types"] = genai.types


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    db_file = tmp_path_factory.mktemp("db") / "test.db"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_file}"
    os.environ.setdefault("GEMINI_API_KEY", "test-key")
    _stub_google_genai()
    for mod in ("database", "models", "main", "practice_store", "practice_router", "verified_store",
                "verified_router", "llm_parser"):
        sys.modules.pop(mod, None)
    main = importlib.import_module("main")
    from fastapi.testclient import TestClient

    return main, TestClient(main.app)


@pytest.fixture()
def fakes(app_env, monkeypatch):
    main, client = app_env
    import grounded_eval
    import hidden_tests

    monkeypatch.setattr(main, "generate_interview_question", lambda **kw: {
        "generated_question": "Lenient login question", "optimal_paradigm": "Linear Scan",
        "optimal_time": "O(N)", "optimal_space": "O(1)", "optimal_solution_text": "Scan once.",
    })
    raw = {"function_name": "accept_login", "params": ["target", "typed"], "reference_solution": LOGIN_CODE,
           "tests": [{"args": t["args"], "expected": t["expected"]} for t in SUITE["tests"]]}
    monkeypatch.setattr(hidden_tests, "_default_llm", lambda prompt: raw)

    async def fake_stream(**kw):
        fake_stream.calls.append(kw)
        yield "Good structure. "
        yield "Watch the edge cases."
    fake_stream.calls = []
    monkeypatch.setattr(main, "stream_teacher_evaluation", fake_stream)
    state = {"metrics": metrics()}

    async def fake_llm(prompt):
        return dict(state["metrics"])
    monkeypatch.setattr(grounded_eval, "_call_llm", fake_llm)
    return main, client, state, fake_stream


def _new_question(client, user="api_user"):
    r = client.post("/generate_question", json={"topic": "Strings", "difficulty": "Easy", "interview_type": "DSA"})
    assert r.status_code == 200
    return r.json()["session_id"]


def _finalize(client, sid, transcript, code, user, language="python"):
    with client.websocket_connect(f"/ws/interview/{sid}") as ws:
        ws.send_json({"action": "evaluate_final", "transcript": transcript, "code": code, "user_id": user,
                      "language": language})
        while True:
            msg = ws.receive_json()
            if msg.get("type") == "done" or msg.get("error"):
                return msg


def test_health(app_env):
    assert app_env[1].get("/health").json() == {"status": "ok"}


def test_question_gets_verified_hidden_tests(fakes):
    _, client, _, _ = fakes
    sid = _new_question(client)
    view = client.get(f"/api/tests/{sid}").json()  # background task already ran in TestClient
    assert view["status"] == "ready" and view["signature"] == "def accept_login(target, typed):"
    assert len(view["examples"]) == 3 and view["hidden_count"] == 3

    run = client.post(f"/api/tests/{sid}/run", json={"code": LOGIN_CODE}).json()
    assert run["passed"] == 6 and run["total"] == 6
    assert client.post("/api/tests/unknown/run", json={"code": "x"}).status_code == 409


def test_final_evaluation_is_grounded_and_saved(fakes):
    _, client, state, stream = fakes
    sid = _new_question(client)
    msg = _finalize(client, sid, GOOD_ANSWER, LOGIN_CODE, "api_user")
    v = msg["validation"]
    assert v["score"] == 1.0 and v["tests"]["passed"] == 6
    assert "How your score of 100% was worked out" in msg["teacher_feedback"]
    assert msg["spoken_text"].endswith("Your final score is 100 percent.")
    assert "6 of 6" in stream.calls[-1]["extra_context"]


def test_mismatched_explanation_is_capped_and_progress_updates(fakes):
    _, client, state, _ = fakes
    user = "progress_user"
    state["metrics"] = metrics(explained_paradigm="hash map", paradigm_evidence="I use a hash map",
                               explained_space="O(n)", space_evidence="O(n) space",
                               time_evidence="That is O(n) time", explanation_matches_code=False,
                               mismatch_reason="Explains Two Sum, but the code checks a login.")
    sid = _new_question(client)
    msg = _finalize(client, sid, TWO_SUM_ANSWER, LOGIN_CODE, user)
    assert msg["validation"]["score"] == 0.5 and msg["validation"]["capped"]

    state["metrics"] = metrics()
    sid = _new_question(client)
    _finalize(client, sid, GOOD_ANSWER, LOGIN_CODE, user)

    p = client.get(f"/api/progress/{user}").json()
    assert p["totals"]["interviews"] == 2
    assert [round(e["score"], 2) for e in p["timeline"]] == [0.5, 1.0]
    row = next(r for r in p["topics"] if r["topic"] == "Strings")
    assert row["latest"] == 1.0 and row["trend"] == 0.5
    assert p["next_step"]["action"] in ("warmup", "interview")


def test_java_answer_is_scored_without_tests(fakes):
    _, client, state, stream = fakes
    state["metrics"] = metrics()
    sid = _new_question(client)
    msg = _finalize(client, sid, GOOD_ANSWER, "class Solution { boolean acceptLogin(String a, String b) { return true; } }",
                    "java_user", language="java")
    v = msg["validation"]
    assert v["tests"]["status"] == "unsupported" and "tests" not in v["weights"] and v["score"] == 1.0
    assert "written in Java" in stream.calls[-1]["extra_context"]
    assert client.post(f"/api/tests/{sid}/run", json={"code": "x", "language": "java"}).status_code == 400
    langs = client.get("/api/languages").json()
    assert langs["python"]["tests"] and not langs["java"]["tests"]


def test_behavioral_turn_checklist_matches_final_score(fakes, monkeypatch):
    main, client, state, _ = fakes
    from test_practice import DEP_STORY

    monkeypatch.setattr(main, "generate_interview_question", lambda **kw: {
        "generated_question": "Tell me about a cross-team dependency.", "optimal_paradigm": "BEHAVIORAL",
        "optimal_time": "STAR", "optimal_space": "S,T,A,R", "optimal_solution_text": "A STAR answer.",
    })

    async def fake_turn(**kw):
        yield "Thanks. Please click Finalize."
    monkeypatch.setattr(main, "stream_interviewer_turn", fake_turn)
    state["metrics"] = {
        "situation": {"present": True, "evidence": "needed a new scoring API from the back canteen before a demo on November 20 the back in team was busy"},
        "task": {"present": True, "evidence": "needed a new scoring API from the back canteen before a demo on November 20"},
        "action": {"present": True, "evidence": "I set up a short call with the lead"},
        "result": {"present": True, "evidence": "the API was ready 3 days before the demo"},
    }
    r = client.post("/generate_question", json={"topic": "Cross-Team Collaboration", "interview_type": "BEHAVIORAL"})
    sid = r.json()["session_id"]
    with client.websocket_connect(f"/ws/interview/{sid}") as ws:
        ws.send_json({"transcript": DEP_STORY, "user_id": "star_user"})
        while True:
            msg = ws.receive_json()
            if msg.get("type") == "done":
                break
    turn = msg["validation"]
    assert turn["T"] is False and turn["S"] and turn["A"] and turn["R"] and turn["score"] == 0.85
    final = _finalize(client, sid, "", "", "star_user")
    assert final["validation"]["score"] == 0.85 and final["validation"]["missing_components"] == ["T"]


def test_old_dashboard_still_works(app_env):
    r = app_env[1].get("/api/dashboard/progress_user")
    assert r.status_code == 200
