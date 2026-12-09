"""Evidence-grounded final score for the live interview.

This applies the method of our CSCT 2026 paper (ia/) to the live interview:

  * The LLM only EXTRACTS what the candidate said (approach, time and space
    complexity, or the STAR parts), each with an exact quote from the
    candidate's own spoken answers.
  * Every quote is checked against the transcript with ia.grounding.support
    (fuzzy match >= 0.8).  A claim whose quote cannot be found earns no credit.
  * Claims are compared with the question's rubric by deterministic code
    (ia.paradigms, ia.bigo), and the score is computed by fixed weights below.

Two further checks the paper did not cover, added for the coding round:
  * Hidden test cases (code_runner.py): the code is run, not judged.
  * Explanation vs. code consistency: the LLM compares the spoken explanation
    with the final code.  If they describe different solutions, the score is
    capped at CONSISTENCY_CAP.  This check is an LLM judgement, so the reason
    is shown to the candidate.

DSA weights (sum to 1; the tests weight is dropped when no tests exist):
    tests 0.40 | approach 0.15 | time 0.15 | space 0.10 | consistency 0.20
STAR weights (from the paper): situation 0.15 | task 0.15 | action 0.40 | result 0.30
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Optional

from ia import bigo, paradigms
from ia.grounding import THRESHOLD, support
from ia.rules import DEFAULT_STAR_WEIGHTS

DSA_WEIGHTS = {"tests": 0.40, "approach": 0.15, "time": 0.15, "space": 0.10, "consistency": 0.20}
PARTIAL = 1 / 3  # credit for a claim that is grounded but not the optimal one
CONSISTENCY_CAP = 0.50
LLM_TIMEOUT_S = 30.0
STAR_KEYS = ("situation", "task", "action", "result")
STAR_SHORT = {"situation": "S", "task": "T", "action": "A", "result": "R"}

DSA_PROMPT = """You extract facts from a coding interview. You do NOT grade it.

Question: "{question}"
Expected approach: {paradigm} | expected time: {time} | expected space: {space}

The candidate's spoken answers, in order:
{answers}

The candidate's final code ({language}):
```
{code}
```
{tests}

Fill in this JSON.  Rules:
- explained_* fields: only what the candidate SAID in the spoken answers above, never what the code implies.
  Use null if they did not say it.
- *_evidence: copy the candidate's exact words (a short phrase) that state that claim.  null if the claim is null.
- code_*: what the final code actually does (null if there is no real code).
- explanation_matches_code: true if the spoken explanation describes the same solution as the final code,
  false if it describes a different problem or a different algorithm, null if there is no explanation or no code.
- mismatch_reason: one short sentence when explanation_matches_code is false, otherwise null.
- optimal_code_snippet: a clean, complete, commented {language} solution of the question.

{{
  "explained_paradigm": null,
  "paradigm_evidence": null,
  "explained_time": null,
  "time_evidence": null,
  "explained_space": null,
  "space_evidence": null,
  "code_paradigm": null,
  "code_time": null,
  "code_space": null,
  "code_solves_question": null,
  "explanation_matches_code": null,
  "mismatch_reason": null,
  "optimal_code_snippet": ""
}}"""

STAR_PROMPT = """You extract facts from a behavioral interview answer. You do NOT grade it.

Question: "{question}"

The candidate's spoken answers, in order:
{answers}

For each STAR part decide whether the candidate covered it, and copy their exact words as evidence.
- situation: specific context (where, when, what project).
- task: what the candidate PERSONALLY was responsible for or set out to achieve, in their own words
  ("I was responsible for...", "my job was...", "I had to..."). What the team or project needed, or the
  deadline, belongs to the situation, not the task.
- action: concrete steps THEY took (for example "I listed every task by deadline", "I wrote a script that...").
  Vague lines like "I worked hard", "I managed my time well" or "I tried my best" do NOT count.
- result: what happened AFTER and BECAUSE OF the actions: an outcome such as "we shipped two days early",
  "errors dropped by 30 percent", "the paper was accepted".  These do NOT count as a result:
  a purpose or intention ("so that the app stays stable", "to make sure it works"), a vague verdict
  ("it went fine", "everyone was happy", "it turned out well"), or words that belong to the action.
- Each part needs its own evidence.  Never use the same words as evidence for two parts.
Evidence must be the candidate's exact words; use null when a part is not covered.
reason: a few words on why the part is or is not covered.

{{
  "situation": {{"present": false, "evidence": null, "reason": null}},
  "task": {{"present": false, "evidence": null, "reason": null}},
  "action": {{"present": false, "evidence": null, "reason": null}},
  "result": {{"present": false, "evidence": null, "reason": null}}
}}"""

# Deterministic checks on top of the LLM's judgement (the LLM tends to be lenient).
VAGUE_ACTION = re.compile(
    r"\b(worked (really |very |so )?hard|tried (my|our) (best|hardest)|did (my|our) best|gave it (my|our) all|"
    r"managed (my|our) time( well)?|put in (a lot of )?(effort|time)|stayed focused|took care of (it|everything)|"
    r"got (it|everything) done|handled (it|everything)|focused on (it|the work))\b"
)
FILLER = {"i", "we", "my", "our", "the", "a", "an", "and", "so", "to", "it", "that", "just", "really", "very",
          "well", "all", "everything", "then", "also", "of", "on", "in", "for", "with", "was", "were", "had",
          "have", "be", "been", "is", "are", "me", "us", "out", "up", "get", "got", "did", "do"}
OUTCOME_SIGNAL = re.compile(
    r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twenty|hundred|thousand|half|twice|double[ds]?|"
    r"percent|per cent|on time|early|ahead|before the deadline|within|days?|weeks?|hours?|minutes?)\b|"
    r"\b(submitted|shipped|delivered|launched|released|deployed|fixed|resolved|reduced|increased|improved|cut|"
    r"saved|grew|won|completed|finished|merged|passed|accepted|published|met|achieved|promoted|received|"
    r"praised|recognized|recognised|adopted|approved|closed|dropped|decreased|raised|hired|signed|retained|"
    r"converted|scored|ranked|awarded|selected|went live|zero|no more|fewer|faster|lower|higher|more|"
    r"renewed|extended|restored|recovered|secured|landed|onboarded|prevented|avoided|stopped|succeeded|"
    r"led to|resulted in|ended up|became|now)\b"
)


FIRST_PERSON = re.compile(r"\b(i|i'm|i've|i'd|me|my|myself|mine)\b")


def _too_vague(part: str, quote: Optional[str]) -> bool:
    """Deterministic floor: vague phrasing never earns credit.

    task:   must say what the candidate (I / my / me) owned, not only what the project needed
    action: must contain concrete steps, not only "worked hard" phrases
    result: must name an outcome (a number, a time, or an outcome word)
    """
    text = (quote or "").lower()
    if part == "task":
        return not FIRST_PERSON.search(text)
    if part == "action":
        rest = VAGUE_ACTION.sub(" ", text)
        words = [w for w in re.findall(r"[a-z']+", rest) if w not in FILLER and len(w) > 2]
        return len(words) < 3
    if part == "result":
        return not OUTCOME_SIGNAL.search(text)
    return False


# ---------------------------------------------------------------- transcript
def spoken_answers(chat_messages: list[dict]) -> list[str]:
    """The candidate's own spoken/typed answers (code snapshots excluded)."""
    out = []
    for m in chat_messages or []:
        if m.get("role") == "user":
            text = str(m.get("content") or "").strip()
            if text:
                out.append(text)
    return out


def _numbered(answers: list[str]) -> str:
    if not answers:
        return "(the candidate did not say anything)"
    return "\n".join(f"{i}. {a}" for i, a in enumerate(answers, 1))


# ---------------------------------------------------------------- LLM extraction
async def _call_llm(prompt: str) -> dict:
    from google.genai import types

    from llm_parser import PRO_MODELS, client

    last = None
    for model in PRO_MODELS:
        try:
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=model, contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                ),
                timeout=LLM_TIMEOUT_S,
            )
            data = json.loads(resp.text)
            if isinstance(data, dict):
                return data
        except Exception as err:  # noqa: BLE001
            last = err
            print(f"[grounded] model {model} failed: {err}")
    raise RuntimeError(f"all models failed: {last}")


async def extract_dsa(session, chat_messages: list[dict], code: str, tests_summary: str = "", llm=None,
                      language: str = "Python") -> dict:
    prompt = DSA_PROMPT.format(language=language,
        question=session.generated_question, paradigm=session.optimal_paradigm, time=session.optimal_time,
        space=session.optimal_space, answers=_numbered(spoken_answers(chat_messages)),
        code=code or "(no code)", tests=f"Automated tests: {tests_summary}" if tests_summary else "",
    )
    try:
        data = await (llm or _call_llm)(prompt)
        data["llm_ok"] = True
        return data
    except Exception as err:  # noqa: BLE001
        print(f"[grounded] DSA extraction failed: {err}")
        return {"llm_ok": False}


async def extract_star(session, chat_messages: list[dict], llm=None) -> dict:
    prompt = STAR_PROMPT.format(question=session.generated_question,
                                answers=_numbered(spoken_answers(chat_messages)))
    try:
        data = await (llm or _call_llm)(prompt)
        data["llm_ok"] = True
        return data
    except Exception as err:  # noqa: BLE001
        print(f"[grounded] STAR extraction failed: {err}")
        return {"llm_ok": False}


# ---------------------------------------------------------------- deterministic scoring
def _clean(value: Any) -> Optional[str]:
    if value is None:
        return None
    s = str(value).strip()
    return None if s.lower() in {"", "null", "none", "n/a", "unknown", "not stated"} else s


def _grounded(claim: Optional[str], quote: Optional[str], transcript: str) -> tuple[bool, float]:
    if claim is None:
        return False, 0.0
    s = support(quote, transcript)
    return s >= THRESHOLD, round(s, 3)


def _paradigm_matches(claim: str, expected: str) -> bool:
    c, e = paradigms.normalize(claim), paradigms.normalize(expected)
    if c and e and "other" not in (c, e):
        return c == e
    a = re.sub(r"[^a-z0-9 ]", " ", claim.lower()).split()
    b = re.sub(r"[^a-z0-9 ]", " ", (expected or "").lower()).split()
    if not a or not b:
        return False
    sa, sb = " ".join(a), " ".join(b)
    return sa in sb or sb in sa or len(set(a) & set(b)) / len(set(a) | set(b)) >= 0.5


def _complexity_status(claim: Optional[str], expected: str) -> str:
    """'optimal' | 'worse' | 'wrong' | 'unclear' (claim not None)."""
    rel = bigo.compare(claim, [expected])
    if rel == "optimal":
        return "optimal"
    if rel == "worse":
        return "worse"
    if rel == "better_than_possible":
        return "wrong"
    # unverifiable: fall back to a plain text comparison
    a = re.sub(r"\s+", "", (claim or "").lower())
    b = re.sub(r"\s+", "", (expected or "").lower())
    return "optimal" if a and a == b else "unclear"


def score_dsa(metrics: dict, session, chat_messages: list[dict], code: str, test_report: Optional[dict]) -> dict:
    transcript = "\n".join(spoken_answers(chat_messages))
    llm_ok = bool(metrics.get("llm_ok"))
    parts: dict[str, dict] = {}

    # 1. hidden tests
    if test_report and test_report.get("status") in ("ok", "timeout", "compile_error", "no_code"):
        total = test_report.get("total") or 0
        rate = (test_report.get("passed", 0) / total) if total else 0.0
        parts["tests"] = {"credit": rate, "detail": f"{test_report.get('passed', 0)}/{total} passed"}

    # 2-4. grounded explanation
    claims = {}
    for key, field, ev, expected in (
        ("approach", "explained_paradigm", "paradigm_evidence", session.optimal_paradigm),
        ("time", "explained_time", "time_evidence", session.optimal_time),
        ("space", "explained_space", "space_evidence", session.optimal_space),
    ):
        claim = _clean(metrics.get(field))
        quote = _clean(metrics.get(ev))
        ok, sup = _grounded(claim, quote, transcript)
        if not llm_ok:
            status = "not_analysed"
        elif claim is None:
            status = "not_said"
        elif not ok:
            status = "not_grounded"
        elif key == "approach":
            status = "optimal" if _paradigm_matches(claim, expected) else "different"
        else:
            status = _complexity_status(claim, expected)
        credit = {"optimal": 1.0, "worse": PARTIAL, "different": PARTIAL, "unclear": PARTIAL}.get(status, 0.0)
        claims[key] = {"claim": claim, "evidence": quote, "support": sup, "expected": expected, "status": status}
        if llm_ok:
            parts[key] = {"credit": credit, "detail": status}

    # 5. explanation vs. code
    said_something = any(c["status"] not in ("not_said", "not_grounded", "not_analysed") for c in claims.values())
    has_code = bool((code or "").strip()) and not (test_report or {}).get("status") == "no_code"
    match = metrics.get("explanation_matches_code")
    if not llm_ok:
        consistency = {"value": "unknown", "reason": None}
    elif not said_something or not has_code:
        consistency = {"value": "unknown", "reason": "Needs both a spoken explanation and code."}
        parts["consistency"] = {"credit": 0.0, "detail": "missing explanation or code"}
    else:
        value = "no" if match is False else "yes" if match is True else "unknown"
        # Deterministic cross-check: the complexity the candidate claimed vs. what the code does.
        said_t, code_t = bigo.canonicalize(claims["time"]["claim"]), bigo.canonicalize(_clean(metrics.get("code_time")))
        reason = _clean(metrics.get("mismatch_reason"))
        if value == "yes" and said_t and code_t and bigo.rank(said_t) is not None and bigo.rank(code_t) is not None \
                and bigo.rank(said_t) < bigo.rank(code_t):
            value = "no"
            reason = f"You said {said_t}, but your code runs in {code_t}."
        consistency = {"value": value, "reason": reason}
        parts["consistency"] = {"credit": 1.0 if value == "yes" else 0.0, "detail": value}

    used = {k: DSA_WEIGHTS[k] for k in parts}
    weight_sum = sum(used.values())
    score = sum(DSA_WEIGHTS[k] * p["credit"] for k, p in parts.items()) / weight_sum if weight_sum else 0.0
    capped = consistency["value"] == "no" and score > CONSISTENCY_CAP
    if capped:
        score = CONSISTENCY_CAP
    expl_keys = [k for k in ("approach", "time", "space") if k in parts]
    expl_w = sum(DSA_WEIGHTS[k] for k in expl_keys)
    explanation_score = (sum(DSA_WEIGHTS[k] * parts[k]["credit"] for k in expl_keys) / expl_w) if expl_w else None

    return {
        "score": round(score, 3),
        "weights": used,
        "parts": parts,
        "claims": claims,
        "consistency": consistency,
        "capped": capped,
        "explanation_score": None if explanation_score is None else round(explanation_score, 3),
        "llm_ok": llm_ok,
        "paradigm_correct": claims["approach"]["status"] == "optimal",
        "time_complexity_correct": claims["time"]["status"] == "optimal",
        "space_complexity_correct": claims["space"]["status"] == "optimal",
        "code_analysis": {k: _clean(metrics.get(k)) for k in ("code_paradigm", "code_time", "code_space")},
    }


def score_star(metrics: dict, chat_messages: list[dict]) -> dict:
    transcript = "\n".join(spoken_answers(chat_messages))
    llm_ok = bool(metrics.get("llm_ok"))
    comps = {}
    for k in STAR_KEYS:
        item = metrics.get(k) if isinstance(metrics.get(k), dict) else {}
        present = bool(item.get("present"))
        quote = _clean(item.get("evidence"))
        sup = support(quote, transcript) if present else 0.0
        if not present:
            status = "missing"
        elif sup < THRESHOLD:
            status = "not_grounded"
        elif _too_vague(k, quote):
            status = "too_vague"
        elif any(c["status"] == "covered" and c["evidence"] and support(quote, c["evidence"]) >= THRESHOLD
                 for c in comps.values()):
            status = "reused"  # e.g. the "task" is just words already used for the situation
        else:
            status = "covered"
        covered = status == "covered"
        comps[k] = {"present": covered, "evidence": quote if present and sup >= THRESHOLD else None,
                    "support": round(sup, 3), "status": status, "reason": _clean(item.get("reason"))}
    flags = {k: comps[k]["present"] for k in STAR_KEYS}
    score = sum(DEFAULT_STAR_WEIGHTS[k] for k in STAR_KEYS if flags[k])
    missing = [STAR_SHORT[k] for k in sorted(STAR_KEYS, key=lambda k: -DEFAULT_STAR_WEIGHTS[k]) if not flags[k]]
    out = {
        "score": round(score, 3),
        "weights": dict(DEFAULT_STAR_WEIGHTS),
        "components": comps,
        "missing_components": missing,
        "llm_ok": llm_ok,
    }
    for k in STAR_KEYS:  # keys the existing frontend and PerformanceRecord use
        out[STAR_SHORT[k]] = flags[k]
        out[f"{k}_covered"] = flags[k]
    out["paradigm_correct"] = flags["situation"] and flags["task"]
    out["time_complexity_correct"] = flags["action"]
    out["space_complexity_correct"] = flags["result"]
    return out


# ---------------------------------------------------------------- explanation for the candidate
def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def _q(text: Optional[str]) -> str:
    return f"“{text}”" if text else ""


def dsa_notes(result: dict, test_report: Optional[dict]) -> list[str]:
    notes = []
    w = result["weights"]
    if "tests" in result["parts"]:
        notes.append(f"Hidden tests ({_pct(w['tests'])} of the score): {_tests_sentence(test_report)}")
    elif test_report and test_report.get("status") == "unsupported":
        notes.append(test_report["error"].replace("Hidden tests run", "Hidden tests only run")
                     + " So this score uses your explanation only.")
    else:
        notes.append("Hidden tests were not available for this question, so the score uses your explanation only.")
    if not result["llm_ok"]:
        notes.append("Your spoken explanation could not be analysed this time (the language model did not respond).")
        return notes
    names = {"approach": "Approach", "time": "Time complexity", "space": "Space complexity"}
    for key, c in result["claims"].items():
        label = f"{names[key]} ({_pct(w.get(key, 0))})"
        st = c["status"]
        if st == "optimal":
            notes.append(f"{label}: you said {_q(c['evidence'])}, which matches the expected {c['expected']}.")
        elif st in ("worse", "different", "unclear"):
            notes.append(f"{label}: you said {c['claim']}, but the expected answer is {c['expected']} (partial credit).")
        elif st == "wrong":
            notes.append(f"{label}: you said {c['claim']}, which is not possible here; the expected answer is "
                         f"{c['expected']}.")
        elif st == "not_grounded":
            notes.append(f"{label}: this could not be found in your own words, so it earned no credit.")
        else:
            notes.append(f"{label}: you didn't say it, so it earned no credit.")
    cons = result["consistency"]
    cw = _pct(w.get("consistency", 0))
    if cons["value"] == "yes":
        notes.append(f"Explanation matches code ({cw}): yes.")
    elif cons["value"] == "no":
        reason = f" {cons['reason']}" if cons.get("reason") else ""
        cap = f" Because of this the score is capped at {_pct(CONSISTENCY_CAP)}." if result["capped"] else ""
        notes.append(f"Explanation matches code ({cw}): no.{reason}{cap}")
    else:
        notes.append(f"Explanation matches code ({cw}): not checked, because it needs both a spoken explanation and code.")
    return notes


def _tests_sentence(report: Optional[dict]) -> str:
    if not report:
        return "not run."
    if report["status"] == "no_code":
        return "not run, because the editor only had the starter code."
    if report["status"] == "compile_error":
        return f"your code did not run ({report['error']})."
    s = f"{report['passed']} of {report['total']} passed"
    if report["status"] == "timeout":
        s += ", then the run was stopped (an infinite loop, or too slow)"
    return s + "."


REUSED_HINT = {
    "situation": "",
    "task": "Say what you personally were responsible for (\"I was responsible for...\").",
    "action": "Describe the steps you took separately.",
    "result": "Say what happened as a result, ideally with a number.",
}


def star_notes(result: dict) -> list[str]:
    if not result["llm_ok"]:
        return ["Your answer could not be analysed this time (the language model did not respond)."]
    notes = []
    for k in STAR_KEYS:
        c = result["components"][k]
        label = f"{k.capitalize()} ({_pct(result['weights'][k])})"
        if c["status"] == "covered":
            notes.append(f"{label}: covered, you said {_q(c['evidence'])}.")
        elif c["status"] == "too_vague":
            hint = {"task": "say what you personally were responsible for (\"I was responsible for...\")",
                    "action": "name the concrete steps you took"}.get(
                        k, "say what actually happened, ideally with a number or a clear outcome")
            notes.append(f"{label}: too vague to count ({_q(c['evidence'])}). Next time, {hint}.")
        elif c["status"] == "reused":
            notes.append(f"{label}: the words given for it were already used for another part, so it earned no "
                         f"credit. {REUSED_HINT[k]}")
        elif c["status"] == "not_grounded":
            notes.append(f"{label}: could not be found in your own words, so it earned no credit.")
        else:
            notes.append(f"{label}: missing." + (" Say what happened as a result, ideally with a number."
                                                 if k == "result" else ""))
    return notes


def notes_markdown(notes: list[str], score: float) -> str:
    lines = [f"**How your score of {_pct(score)} was worked out**", ""]
    lines += [f"- {n}" for n in notes]
    return "\n".join(lines)
