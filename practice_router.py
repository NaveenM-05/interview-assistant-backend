"""HTTP endpoints for hidden tests and the progress dashboard.

    GET  /api/tests/{session_id}        -> test-suite status, function signature, visible examples
    POST /api/tests/{session_id}/run    -> run the editor code on all tests (hidden ones show pass/fail only)
    GET  /api/progress/{user_id}        -> scores over time, per-topic summary, suggested next step

Mounted in main.py with app.include_router(practice_router).
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

import code_runner
import practice_store as store  # importing registers the new tables before create_all
import progress_service
import hidden_tests
import verified_service

router = APIRouter(prefix="/api", tags=["practice"])


class RunRequest(BaseModel):
    code: str
    language: str = "python"


def build_suite_for_session(session_id: str, question: str, solution_text: str) -> None:
    """Background task started by /generate_question for DSA questions."""
    try:
        suite = hidden_tests.build_suite(question, solution_text)
        store.save_suite(session_id, suite)
        print(f"[tests] session {session_id}: {suite['status']} "
              f"({suite.get('kept', 0)}/{suite.get('generated', 0)} cases kept)")
    except Exception as err:  # noqa: BLE001
        print(f"[tests] could not build tests for {session_id}: {err}")
        try:
            store.save_suite(session_id, {"status": "unavailable", "reason": str(err), "tests": []})
        except Exception:  # noqa: BLE001
            pass


@router.get("/tests/{session_id}")
async def get_tests(session_id: str):
    status, suite = await run_in_threadpool(store.load_suite, session_id)
    return hidden_tests.public_view(suite, status)


@router.post("/tests/{session_id}/run")
async def run_tests(session_id: str, payload: RunRequest):
    status, suite = await run_in_threadpool(store.load_suite, session_id)
    if status != "ready" or not suite:
        raise HTTPException(status_code=409, detail="Tests are not ready for this question yet.")
    if not code_runner.can_run(payload.language):
        raise HTTPException(status_code=400, detail="Hidden tests run for Python and JavaScript only.")
    return await run_in_threadpool(code_runner.run_tests, payload.code, suite, None, False, payload.language)


def _progress(user_id: str) -> dict:
    interviews = store.load_results(user_id)
    try:
        warmups = store.load_warmups(user_id)
    except Exception as err:  # noqa: BLE001
        print(f"[progress] warm-ups unavailable: {err}")
        warmups = []
    return progress_service.build_progress(
        user_id, interviews, warmups, verified_service.gated_topics(), verified_service.UNLOCK_THRESHOLD
    )


@router.get("/languages")
def get_languages():
    """Editor languages and whether this server can run hidden tests for them."""
    return {lang: {"name": name, "tests": code_runner.can_run(lang)}
            for lang, name in code_runner.LANGUAGE_NAMES.items()}


@router.get("/progress/{user_id}")
async def get_progress(user_id: str):
    try:
        return await run_in_threadpool(_progress, user_id)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Could not load progress: {err}") from err
