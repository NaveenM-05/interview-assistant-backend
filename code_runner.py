"""Run a candidate's Python code against test cases in a separate process.

Used by the live interview: instead of asking the LLM whether the code is
correct, the code is executed on hidden test cases and the pass rate becomes
part of the score.

How a run works
  * The code and the tests go to a fresh ``python -I`` child process over stdin.
  * The child gets a temporary working folder and an almost empty environment,
    so it cannot see the server's .env or API keys.
  * Dangerous modules (os, subprocess, socket, ...) and ``open`` are blocked,
    and on Linux CPU time, memory and file size are capped.
  * The whole run has a wall-clock timeout; tests that did not finish are
    reported as timed out.

This is a practice-app sandbox, not a security boundary.  Do not expose it to
untrusted users without running the backend in a container.

Test-suite format (what hidden_tests.py produces):
    {
      "function_name": "accept_login",
      "params": ["target", "typed"],
      "arg_types": ["any", "any"],          # "any" | "linked_list" | "tree"
      "return_type": "any",                 # "any" | "linked_list" | "tree"
      "compare": "exact",                   # "exact" | "unordered" | "float"
      "tests": [{"args": [...], "expected": ..., "hidden": false}, ...]
    }
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Optional

DEFAULT_TIMEOUT_S = float(os.getenv("CODE_RUN_TIMEOUT_S", "6"))
MAX_CODE_CHARS = 20_000
MAX_OUTPUT_CHARS = 400

# Runs inside the child process.  Reads {"code", "suite"} from stdin and prints
# one JSON line per test so partial results survive a timeout.
HARNESS = r'''
import builtins, copy, inspect, json, sys, time

BLOCKED = {"os", "subprocess", "socket", "shutil", "pathlib", "ctypes", "multiprocessing",
           "signal", "importlib", "pty", "resource", "urllib", "http", "requests", "httpx",
           "ftplib", "smtplib", "telnetlib", "webbrowser", "asyncio", "sqlite3", "pickle",
           "marshal", "tempfile", "glob", "io", "_io", "posix", "nt", "builtins", "gc"}

def _limits(cpu_s):
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
        mem = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1 << 20, 1 << 20))
    except Exception:
        pass   # Windows: no resource module; the parent's timeout still applies

payload = json.loads(sys.stdin.read())
_limits(int(payload.get("cpu_s", 5)))
suite = payload["suite"]

class ListNode:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next

class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val, self.left, self.right = val, left, right

def to_list_node(values):
    head = None
    for v in reversed(values or []):
        head = ListNode(v, head)
    return head

def from_list_node(node):
    out, seen = [], 0
    while node is not None and seen < 100000:
        out.append(node.val); node = node.next; seen += 1
    return out

def to_tree(values):
    if not values or values[0] is None:
        return None
    nodes = [None if v is None else TreeNode(v) for v in values]
    kids = nodes[::-1]; root = kids.pop()
    for n in nodes:
        if n is not None:
            if kids: n.left = kids.pop()
            if kids: n.right = kids.pop()
    return root

def from_tree(root):
    out, q = [], [root]
    while q:
        n = q.pop(0)
        if n is None:
            out.append(None); continue
        out.append(n.val); q.append(n.left); q.append(n.right)
    while out and out[-1] is None:
        out.pop()
    return out

def encode(value, kind):
    if kind == "linked_list" and (value is None or hasattr(value, "next")):
        return from_list_node(value)
    if kind == "tree" and (value is None or hasattr(value, "left")):
        return from_tree(value)
    if isinstance(value, (set, frozenset)):
        return sorted(value, key=repr)
    if isinstance(value, tuple):
        return [encode(v, "any") for v in value]
    if isinstance(value, list):
        return [encode(v, "any") for v in value]
    if isinstance(value, dict):
        return {str(k): encode(v, "any") for k, v in value.items()}
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return repr(value)

def decode(value, kind):
    if kind == "linked_list":
        return to_list_node(value)
    if kind == "tree":
        return to_tree(value)
    return copy.deepcopy(value)

ns = {"__name__": "__candidate__", "ListNode": ListNode, "TreeNode": TreeNode,
      "List": list, "Dict": dict, "Optional": object, "Tuple": tuple}
real_import = builtins.__import__

def guarded_import(name, *args, **kwargs):
    if name.split(".")[0] in BLOCKED:
        raise ImportError(f"import of '{name}' is not allowed in the interview sandbox")
    return real_import(name, *args, **kwargs)

def no_open(*a, **k):
    raise PermissionError("file access is not allowed in the interview sandbox")

try:
    import typing, collections, heapq, bisect, math, itertools, functools, string, re, random, operator, copy, dataclasses, enum, statistics, fractions, decimal, array  # noqa: F401,E401  (pre-load: they import blocked modules internally)
    builtins.__import__ = guarded_import
    builtins.open = no_open
    exec(compile(payload["code"], "<your code>", "exec"), ns)
except BaseException as err:  # noqa: BLE001
    print(json.dumps({"compile_error": f"{type(err).__name__}: {err}"}), flush=True)
    sys.exit(0)

name = suite.get("function_name") or ""
n_args = len((suite.get("tests") or [{}])[0].get("args", []))

def own_functions():
    return [v for v in ns.values() if inspect.isfunction(v) and v.__code__.co_filename == "<your code>"]

def resolve():
    f = ns.get(name)
    if inspect.isfunction(f):
        return f, name
    sol = ns.get("Solution")
    if inspect.isclass(sol):
        inst = sol()
        if hasattr(inst, name):
            return getattr(inst, name), f"Solution.{name}"
        methods = [m for m, v in vars(sol).items() if inspect.isfunction(v) and not m.startswith("_")]
        if len(methods) == 1:
            return getattr(inst, methods[0]), f"Solution.{methods[0]}"
    funcs = own_functions()
    if len(funcs) == 1:
        return funcs[0], funcs[0].__name__
    fits = []
    for fn in funcs:
        try:
            params = [p for p in inspect.signature(fn).parameters.values()
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        except (TypeError, ValueError):
            continue
        if len(params) == n_args and not fn.__name__.startswith("_"):
            fits.append(fn)
    if len(fits) >= 1:
        return fits[-1], fits[-1].__name__
    return None, None

fn, used = resolve()
if fn is None:
    found = ", ".join(f.__name__ for f in own_functions()) or "none"
    print(json.dumps({"compile_error": f"Couldn't find the function to test. Name your function '{name}' "
                                       f"(functions found: {found})."}), flush=True)
    sys.exit(0)
print(json.dumps({"function_used": used}), flush=True)

arg_types = suite.get("arg_types") or []
ret_type = suite.get("return_type") or "any"
sys.setrecursionlimit(10000)
for i, test in enumerate(suite["tests"]):
    args = [decode(a, arg_types[j] if j < len(arg_types) else "any") for j, a in enumerate(test.get("args", []))]
    t0 = time.perf_counter()
    try:
        result = fn(*args)
        print(json.dumps({"i": i, "got": encode(result, ret_type),
                          "ms": round((time.perf_counter() - t0) * 1000, 2)}), flush=True)
    except BaseException as err:  # noqa: BLE001
        print(json.dumps({"i": i, "error": f"{type(err).__name__}: {err}"[:300],
                          "ms": round((time.perf_counter() - t0) * 1000, 2)}), flush=True)
'''


# JavaScript: same protocol as HARNESS, run by Node.  The candidate's code runs in a
# separate vm context with no require(), process or file access, and every call has
# its own timeout.
JS_HARNESS = r"""
const vm = require('vm');
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (d) => { input += d; });
process.stdin.on('end', () => main(JSON.parse(input)));
const out = (o) => process.stdout.write(JSON.stringify(o) + '\n');

function main(payload) {
  const suite = payload.suite;
  class ListNode { constructor(val = 0, next = null) { this.val = val; this.next = next; } }
  class TreeNode { constructor(val = 0, left = null, right = null) { this.val = val; this.left = left; this.right = right; } }
  const noop = () => {};
  const ctx = vm.createContext({ ListNode, TreeNode, console: { log: noop, error: noop, warn: noop, info: noop } });
  try {
    vm.runInContext(payload.code, ctx, { timeout: 2000, filename: 'your code' });
  } catch (err) {
    out({ compile_error: `${err && err.name ? err.name : 'Error'}: ${err && err.message ? err.message : err}` });
    return;
  }
  const has = (n) => { try { return vm.runInContext(`typeof ${n}`, ctx) !== 'undefined'; } catch { return false; } };
  const get = (n) => vm.runInContext(n, ctx);
  const name = suite.function_name || '';
  const camel = name.replace(/_([a-z0-9])/g, (_, c) => c.toUpperCase());
  const nArgs = ((suite.tests || [{}])[0].args || []).length;
  const code = payload.code;
  const declared = new Set();
  for (const m of code.matchAll(/function\s+([A-Za-z_$][\w$]*)/g)) declared.add(m[1]);
  for (const m of code.matchAll(/(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:function|\(|[A-Za-z_$][\w$]*\s*=>)/g)) declared.add(m[1]);

  let fn = null; let used = null;
  for (const n of [name, camel]) {
    if (n && has(n) && typeof get(n) === 'function' && !/^class\s/.test(String(get(n)))) { fn = get(n); used = n; break; }
  }
  if (!fn && has('Solution')) {
    const Sol = get('Solution');
    try {
      const inst = new Sol();
      const methods = Object.getOwnPropertyNames(Object.getPrototypeOf(inst)).filter((m) => m !== 'constructor' && typeof inst[m] === 'function');
      const pick = [name, camel].find((n) => methods.includes(n)) || (methods.length === 1 ? methods[0] : null);
      if (pick) { fn = inst[pick].bind(inst); used = `Solution.${pick}`; }
    } catch { /* not a class */ }
  }
  if (!fn) {
    const fns = [...declared].filter((n) => has(n) && typeof get(n) === 'function');
    const fits = fns.length === 1 ? fns : fns.filter((n) => get(n).length === nArgs && !n.startsWith('_'));
    if (fits.length) { used = fits[fits.length - 1]; fn = get(used); }
  }
  if (!fn) {
    out({ compile_error: `Couldn't find the function to test. Name your function '${camel}' (functions found: ${[...declared].join(', ') || 'none'}).` });
    return;
  }
  out({ function_used: used });

  const toList = (vals) => { let h = null; for (let i = (vals || []).length - 1; i >= 0; i--) h = new ListNode(vals[i], h); return h; };
  const toTree = (vals) => {
    if (!vals || !vals.length || vals[0] === null) return null;
    const nodes = vals.map((v) => (v === null ? null : new TreeNode(v)));
    const kids = nodes.slice().reverse(); const root = kids.pop();
    for (const n of nodes) { if (n) { if (kids.length) n.left = kids.pop(); if (kids.length) n.right = kids.pop(); } }
    return root;
  };
  const fromList = (n) => { const o = []; let k = 0; while (n && k++ < 100000) { o.push(n.val); n = n.next; } return o; };
  const fromTree = (r) => { const o = []; const q = [r]; while (q.length) { const n = q.shift(); if (!n) { o.push(null); continue; } o.push(n.val); q.push(n.left, n.right); } while (o.length && o[o.length - 1] === null) o.pop(); return o; };
  const encode = (v, kind) => {
    if (kind === 'linked_list' && (v == null || 'next' in Object(v))) return fromList(v);
    if (kind === 'tree' && (v == null || 'left' in Object(v))) return fromTree(v);
    if (v === undefined) return null;
    if (v instanceof Set || Object.prototype.toString.call(v) === '[object Set]') return [...v].map((x) => encode(x, 'any')).sort();
    if (Object.prototype.toString.call(v) === '[object Map]') return Object.fromEntries([...v].map(([a, b]) => [String(a), encode(b, 'any')]));
    if (Array.isArray(v)) return v.map((x) => encode(x, 'any'));
    if (typeof v === 'bigint') return Number(v);
    if (v && typeof v === 'object') { const o = {}; for (const k of Object.keys(v)) o[k] = encode(v[k], 'any'); return o; }
    return v;
  };
  const argTypes = suite.arg_types || [];
  const retType = suite.return_type || 'any';
  (suite.tests || []).forEach((t, i) => {
    const args = (t.args || []).map((a, j) => {
      const kind = argTypes[j] || 'any';
      return kind === 'linked_list' ? toList(a) : kind === 'tree' ? toTree(a) : JSON.parse(JSON.stringify(a));
    });
    ctx.__fn = fn; ctx.__args = args;
    const t0 = process.hrtime.bigint();
    const ms = () => Math.round(Number(process.hrtime.bigint() - t0) / 1e4) / 100;
    try {
      const result = vm.runInContext('__fn(...__args)', ctx, { timeout: 2000 });
      out({ i, got: encode(result, retType), ms: ms() });
    } catch (err) {
      const msg = err && err.code === 'ERR_SCRIPT_EXECUTION_TIMEOUT' ? 'Timeout: took longer than 2 s' : `${err && err.name ? err.name : 'Error'}: ${err && err.message ? err.message : err}`;
      out({ i, error: msg.slice(0, 300), ms: ms() });
    }
  });
}
"""

RUNNABLE_LANGUAGES = ("python", "javascript")
LANGUAGE_NAMES = {"python": "Python", "javascript": "JavaScript", "java": "Java", "cpp": "C++"}


def normalise_language(language: Optional[str]) -> str:
    lang = (language or "python").strip().lower()
    return {"js": "javascript", "c++": "cpp", "py": "python"}.get(lang, lang if lang in LANGUAGE_NAMES else "python")


def can_run(language: Optional[str]) -> bool:
    lang = normalise_language(language)
    return lang == "python" or (lang == "javascript" and shutil.which("node") is not None)


def _canon(value: Any) -> Any:
    """JSON round-trip so tuples become lists and dict keys become strings."""
    return json.loads(json.dumps(value, default=repr))


def _sort_key(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=repr)


def _float_equal(a: Any, b: Any, tol: float = 1e-6) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_float_equal(x, y, tol) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_float_equal(a[k], b[k], tol) for k in a)
    return a == b


def outputs_match(got: Any, expected: Any, mode: str = "exact") -> bool:
    got, expected = _canon(got), _canon(expected)
    if mode == "unordered" and isinstance(got, list) and isinstance(expected, list):
        # Order of the outer list does not matter; inner lists are sorted too
        # when they hold plain values (e.g. groups of anagrams).
        def norm(lst):
            return sorted((sorted(x, key=_sort_key) if isinstance(x, list) else x for x in lst), key=_sort_key)
        return norm(got) == norm(expected)
    if mode == "float":
        return _float_equal(got, expected)
    return got == expected


def is_starter_code(code: str, language: str = "python") -> bool:
    """True when the editor holds nothing but comments, signatures and ``pass``/braces."""
    if normalise_language(language) != "python":
        text = re.sub(r"/\*.*?\*/", " ", code or "", flags=re.S)
        text = re.sub(r"//[^\n]*", " ", text)
        for pat in (r"#include[^\n]*", r"using\s+namespace\s+\w+\s*;", r"\bclass\s+\w+",
                    r"\bfunction\s*\w*\s*\([^)]*\)",
                    r"\b(const|let|var)\s+\w+\s*=\s*(async\s*)?(\([^)]*\)|\w+)\s*=>",
                    r"\b(public|private|protected|static|final|virtual|inline)\b",
                    r"^[ \t{]*(?!return\b|new\b|throw\b)[\w:<>,\[\]]+\s+\w+\s*\([^)]*\)",  # Java/C++: type name(args)
                    r"^\s*\w+\s*\([^)]*\)\s*(?=\{)"):           # JS class method: name(args) {
            text = re.sub(pat, " ", text, flags=re.M)
        text = re.sub(r"\b(return|null|nullptr|pass)\b", " ", text)
        return not re.sub(r"[\s{}();]", "", text)
    for line in (code or "").splitlines():
        text = line.split("#", 1)[0].strip()
        if not text or text == "pass" or text.startswith(("def ", "class ", "@", '"""', "'''")):
            continue
        return False
    return True


def _child_env() -> dict:
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0"}
    for key in ("SYSTEMROOT", "PATH", "TEMP", "TMP"):  # Windows needs SYSTEMROOT to start Python
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def _short(value: Any) -> Any:
    text = json.dumps(value, default=repr)
    return value if len(text) <= MAX_OUTPUT_CHARS else text[:MAX_OUTPUT_CHARS] + "..."


def run_tests(code: str, suite: dict, timeout_s: float | None = None, reveal_hidden: bool = False,
              language: str = "python") -> dict:
    """Run ``code`` against every test in ``suite``.

    Returns {status, passed, total, hidden_passed, hidden_total, function_used,
    error, ms, results, language}.  ``status`` is "ok", "compile_error", "no_code",
    "timeout" or "unsupported" (no runner for this language).  Details (input,
    expected, got) are only included for visible tests unless ``reveal_hidden`` is True.
    """
    lang = normalise_language(language)
    tests = list(suite.get("tests") or [])
    timeout = timeout_s or DEFAULT_TIMEOUT_S
    report = {"status": "ok", "passed": 0, "total": len(tests), "hidden_passed": 0,
              "hidden_total": sum(1 for t in tests if t.get("hidden")), "function_used": None,
              "error": None, "ms": 0.0, "results": [], "language": lang}
    if not can_run(lang):
        report["status"] = "unsupported"
        report["error"] = (f"Hidden tests run for Python and JavaScript; {LANGUAGE_NAMES[lang]} code is "
                           "reviewed from your explanation and the code itself.")
        return report
    if is_starter_code(code, lang):
        report["status"] = "no_code"
        report["error"] = "No solution yet: the editor only has the starter code."
        report["results"] = [_result(i, t, None, "not run", reveal_hidden) for i, t in enumerate(tests)]
        return report
    if len(code) > MAX_CODE_CHARS:
        report["status"] = "compile_error"
        report["error"] = f"Code is longer than {MAX_CODE_CHARS} characters."
        return report

    payload = json.dumps({"code": code, "suite": {k: v for k, v in suite.items() if k != "reference_solution"},
                          "cpu_s": int(timeout) + 1})
    lines: list[str] = []
    timed_out = False
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="ia_run_") as tmp:
        try:
            cmd = ([sys.executable, "-I", "-c", HARNESS] if lang == "python"
                   else [shutil.which("node"), "--max-old-space-size=256", "-e", JS_HARNESS])
            proc = subprocess.run(
                cmd,
                input=payload, capture_output=True, text=True, timeout=timeout,
                cwd=tmp, env=_child_env(), encoding="utf-8",
            )
            lines = proc.stdout.splitlines()
            stderr = proc.stderr
        except subprocess.TimeoutExpired as err:
            timed_out = True
            out = err.stdout or ""
            if isinstance(out, bytes):
                out = out.decode("utf-8", "replace")
            lines = out.splitlines()
            stderr = ""
    report["ms"] = round((time.perf_counter() - t0) * 1000, 1)

    by_index: dict[int, dict] = {}
    for line in lines:
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue  # the candidate's own print() output
        if not isinstance(msg, dict):
            continue
        if "compile_error" in msg:
            report["status"] = "compile_error"
            report["error"] = msg["compile_error"]
        elif "function_used" in msg:
            report["function_used"] = msg["function_used"]
        elif "i" in msg:
            by_index[int(msg["i"])] = msg

    if report["status"] == "compile_error":
        report["results"] = [_result(i, t, None, "not run", reveal_hidden) for i, t in enumerate(tests)]
        return report
    if not by_index and not timed_out and stderr.strip():
        report["status"] = "compile_error"
        report["error"] = stderr.strip().splitlines()[-1][:300]
    if timed_out:
        report["status"] = "timeout"
        report["error"] = f"Stopped after {timeout:g} s: an infinite loop, or too slow for the larger inputs."

    mode = suite.get("compare") or "exact"
    for i, test in enumerate(tests):
        msg = by_index.get(i)
        if msg is None:
            res = _result(i, test, None, "timeout" if timed_out else "not run", reveal_hidden)
        elif "error" in msg:
            res = _result(i, test, None, msg["error"], reveal_hidden, msg.get("ms"))
        else:
            ok = outputs_match(msg.get("got"), test.get("expected"), mode)
            res = _result(i, test, msg.get("got"), None, reveal_hidden, msg.get("ms"), ok)
        report["results"].append(res)
        if res["passed"]:
            report["passed"] += 1
            if test.get("hidden"):
                report["hidden_passed"] += 1
    return report


def _result(i, test, got, error, reveal, ms=None, passed=False) -> dict:
    hidden = bool(test.get("hidden"))
    res = {"index": i, "hidden": hidden, "passed": bool(passed and not error), "error": error, "ms": ms}
    if reveal or not hidden:
        res.update({"args": _short(test.get("args")), "expected": _short(test.get("expected")),
                    "got": _short(got)})
    return res


def summary_line(report: dict) -> str:
    """One sentence for the teacher prompt and the scoring notes."""
    if not report:
        return "Hidden tests were not available for this question."
    if report["status"] == "unsupported":
        return report["error"]
    if report["status"] == "no_code":
        return "No code was submitted, so the hidden tests were not run."
    if report["status"] == "compile_error":
        return f"The code could not run: {report['error']}"
    line = f"The code passed {report['passed']} of {report['total']} test cases"
    if report["status"] == "timeout":
        line += " before it was stopped (an infinite loop, or too slow)"
    failed = [r for r in report["results"] if not r["passed"] and r.get("error") not in (None, "not run", "timeout")]
    if failed:
        line += f"; one failing case raised {failed[0]['error']}"
    return line + "."
