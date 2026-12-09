import { CheckCircle2, EyeOff, XCircle } from 'lucide-react';

const show = (value) => {
  if (value === undefined) return '—';
  const text = JSON.stringify(value);
  return text.length > 80 ? `${text.slice(0, 80)}…` : text;
};

// Results of a test run: visible examples show input/expected/output; hidden ones only pass or fail.
export default function TestResults({ run }) {
  if (!run) return null;
  const allPassed = run.total > 0 && run.passed === run.total;
  const tone = allPassed ? 'text-good' : run.passed > 0 ? 'text-warn' : 'text-bad';

  return (
    <div className="border-t border-line bg-void/60 px-5 py-4" aria-live="polite">
      <p className="text-sm font-semibold text-white">
        <span className={tone}>
          {run.passed}/{run.total} tests passed
        </span>
        {run.hidden_total > 0 && (
          <span className="ml-2 text-xs font-normal text-mute">
            ({run.hidden_passed}/{run.hidden_total} hidden)
          </span>
        )}
        {run.function_used && (
          <span className="ml-2 font-mono text-xs font-normal text-mute">called {run.function_used}()</span>
        )}
      </p>
      {run.error && <p className="mt-1.5 font-mono text-xs text-bad">{run.error}</p>}

      <ul className="mt-3 max-h-48 space-y-1.5 overflow-y-auto pr-1 text-xs">
        {run.results.map((r) => (
          <li key={r.index} className="flex items-start gap-2">
            {r.passed ? (
              <CheckCircle2 size={14} className="mt-0.5 shrink-0 text-good" aria-label="passed" />
            ) : (
              <XCircle size={14} className="mt-0.5 shrink-0 text-bad" aria-label="failed" />
            )}
            {r.hidden ? (
              <span className="inline-flex items-center gap-1 text-mute">
                <EyeOff size={12} aria-hidden="true" />
                Hidden test {r.index + 1}
                {r.error && !r.passed && r.error !== 'not run' ? ` — ${r.error}` : ''}
              </span>
            ) : (
              <span className="min-w-0 font-mono text-soft">
                <span className="text-ink">{show(r.args)}</span>
                {' → expected '}
                <span className="text-ink">{show(r.expected)}</span>
                {r.error ? (
                  <span className="text-bad"> · {r.error}</span>
                ) : (
                  !r.passed && (
                    <>
                      {', got '}
                      <span className="text-bad">{show(r.got)}</span>
                    </>
                  )
                )}
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
