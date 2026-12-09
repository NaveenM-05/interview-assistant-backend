"""Progress dashboard: scores over time, per-topic summary and a suggested next step.

Pure functions (no database, no FastAPI) so they can be unit-tested; the data
comes from practice_store.load_results (finished live interviews) and
practice_store.load_warmups (finished Verified warm-ups).
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from validator import VALID_BEHAVIORAL_TOPICS, VALID_DSA_TOPICS

WEAK_BELOW = 0.6
TIMELINE_LIMIT = 60


def _iso(value) -> Optional[str]:
    if isinstance(value, datetime):
        return value.replace(microsecond=0).isoformat()
    return str(value) if value else None


def _trend(scores: list[float]) -> Optional[float]:
    """Latest minus first for 2-3 results; average of the last two minus the two before for 4+."""
    if len(scores) < 2:
        return None
    if len(scores) < 4:
        return round(scores[-1] - scores[0], 3)
    return round((scores[-1] + scores[-2]) / 2 - (scores[-3] + scores[-4]) / 2, 3)


def build_progress(user_id: str, interviews: list[dict], warmups: list[dict],
                   gated_topics: list[str], threshold: float) -> dict:
    events = sorted(interviews + warmups, key=lambda e: _iso(e.get("created_at")) or "")
    timeline = [
        {
            "date": _iso(e.get("created_at")),
            "kind": e["kind"],
            "interview_type": e.get("interview_type"),
            "topic": e["topic"],
            "score": round(float(e["score"]), 3),
            "tests_passed": e.get("tests_passed"),
            "tests_total": e.get("tests_total"),
        }
        for e in events
    ][-TIMELINE_LIMIT:]

    topics: dict[str, dict] = {}
    for e in events:
        t = topics.setdefault(e["topic"], {
            "topic": e["topic"],
            "interview_type": e.get("interview_type") or ("BEHAVIORAL" if e["topic"] in VALID_BEHAVIORAL_TOPICS else "DSA"),
            "scores": [], "warmup_scores": [], "last_practiced": None,
        })
        (t["scores"] if e["kind"] == "interview" else t["warmup_scores"]).append(float(e["score"]))
        t["last_practiced"] = _iso(e.get("created_at"))

    topic_rows = []
    for t in topics.values():
        s, w = t.pop("scores"), t.pop("warmup_scores")
        warm_best = max(w) if w else None
        gated = t["topic"] in gated_topics
        topic_rows.append({
            **t,
            "interviews": len(s),
            "latest": round(s[-1], 3) if s else None,
            "best": round(max(s), 3) if s else None,
            "average": round(sum(s) / len(s), 3) if s else None,
            "trend": _trend(s),
            "history": [round(x, 3) for x in s[-10:]],
            "warmups": len(w),
            "warmup_best": None if warm_best is None else round(warm_best, 3),
            "gated": gated,
            "unlocked": (not gated) or (warm_best is not None and warm_best >= threshold - 1e-9),
        })
    topic_rows.sort(key=lambda r: (r["latest"] if r["latest"] is not None else 2.0, r["topic"]))

    scores = [e["score"] for e in interviews]
    tests = [(e.get("tests_passed"), e.get("tests_total")) for e in interviews if e.get("tests_total")]
    totals = {
        "interviews": len(interviews),
        "warmups": len(warmups),
        "topics_practised": len(topic_rows),
        "average_score": round(sum(scores[-10:]) / len(scores[-10:]), 3) if scores else None,
        "best_score": round(max(scores), 3) if scores else None,
        "tests_pass_rate": round(sum(p for p, _ in tests) / sum(t for _, t in tests), 3) if tests else None,
        "trend": _trend(scores),
    }
    weakest = [r for r in topic_rows if r["latest"] is not None and r["latest"] < WEAK_BELOW][:3]

    return {
        "user_id": user_id,
        "threshold": threshold,
        "totals": totals,
        "timeline": timeline,
        "topics": topic_rows,
        "weakest": weakest,
        "next_step": next_step(topic_rows, gated_topics, threshold),
    }


def next_step(rows: list[dict], gated_topics: list[str], threshold: float) -> dict:
    """One concrete suggestion, in priority order."""
    by_topic = {r["topic"]: r for r in rows}
    pct = lambda x: f"{round(x * 100)}%"  # noqa: E731

    # 1. A coding interview went badly: retry that topic.
    weak = [r for r in rows if r["latest"] is not None and r["latest"] < WEAK_BELOW]
    if weak:
        r = weak[0]
        return {"action": "interview", "topic": r["topic"], "interview_type": r["interview_type"],
                "reason": f"Your last {r['topic']} interview scored {pct(r['latest'])}. Try another one to lift it."}
    # 2. A warm-up is passed but the coding round was never tried.
    for r in rows:
        if r["gated"] and r["unlocked"] and r["warmups"] and not r["interviews"]:
            return {"action": "interview", "topic": r["topic"], "interview_type": "DSA",
                    "reason": f"You unlocked {r['topic']}. Take the coding interview while it is fresh."}
    # 3. A warm-up was started but is below the unlock threshold.
    for r in rows:
        if r["gated"] and not r["unlocked"] and r["warmups"]:
            return {"action": "warmup", "topic": r["topic"], "interview_type": "DSA",
                    "reason": f"Your best {r['topic']} warm-up is {pct(r['warmup_best'] or 0)}; "
                              f"{pct(threshold)} unlocks the coding round."}
    # 4. A DSA topic never practised.
    for topic in VALID_DSA_TOPICS:
        if topic not in by_topic:
            if topic in gated_topics:
                return {"action": "warmup", "topic": topic, "interview_type": "DSA",
                        "reason": f"You haven't practised {topic} yet. Start with the warm-up."}
            return {"action": "interview", "topic": topic, "interview_type": "DSA",
                    "reason": f"You haven't practised {topic} yet."}
    # 5. Everything practised: the lowest latest score.
    scored = [r for r in rows if r["latest"] is not None]
    if scored:
        r = scored[0]
        return {"action": "interview", "topic": r["topic"], "interview_type": r["interview_type"],
                "reason": f"{r['topic']} is your lowest topic at {pct(r['latest'])}."}
    return {"action": "interview", "topic": VALID_DSA_TOPICS[0], "interview_type": "DSA",
            "reason": "Start with a first mock interview."}
