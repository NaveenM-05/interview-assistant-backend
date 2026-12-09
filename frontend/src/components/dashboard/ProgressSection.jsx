import { ArrowRight, Lock, Minus, Sparkles, Table2, TrendingDown, TrendingUp, Unlock } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { USER_ID } from '../../config';
import { getProgress } from '../../lib/api';
import { toPercent } from '../../lib/topics';
import Button from '../ui/Button';

// Two categorical series, validated for colour-blind separation on the dark surface
// (dataviz validator: CVD ΔE 27.5). Shape is a second cue: circles vs squares.
const SERIES = {
  interview: { color: '#338ced', label: 'Mock interview' },
  warmup: { color: '#e76624', label: 'Warm-up' },
};

const W = 720;
const H = 260;
const PAD = { top: 16, right: 20, bottom: 28, left: 40 };

const fmtDate = (iso) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : '';

function Legend() {
  return (
    <ul className="flex flex-wrap gap-4 text-xs text-soft" aria-label="Legend">
      {Object.entries(SERIES).map(([key, s]) => (
        <li key={key} className="inline-flex items-center gap-1.5">
          <svg width="16" height="10" aria-hidden="true">
            {key === 'interview' ? (
              <>
                <line x1="0" y1="5" x2="16" y2="5" stroke={s.color} strokeWidth="2" />
                <circle cx="8" cy="5" r="3.5" fill={s.color} />
              </>
            ) : (
              <rect x="4" y="1" width="8" height="8" rx="1.5" fill={s.color} />
            )}
          </svg>
          {s.label}
        </li>
      ))}
    </ul>
  );
}

function ScoreTimeline({ timeline, threshold }) {
  const [active, setActive] = useState(null);
  const n = timeline.length;
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const x = (i) => PAD.left + (n === 1 ? innerW / 2 : (i / (n - 1)) * innerW);
  const y = (score) => PAD.top + (1 - score) * innerH;

  const points = timeline.map((e, i) => ({ ...e, i, cx: x(i), cy: y(e.score) }));
  const interviewPath = points
    .filter((p) => p.kind === 'interview')
    .map((p, k) => `${k === 0 ? 'M' : 'L'}${p.cx.toFixed(1)},${p.cy.toFixed(1)}`)
    .join(' ');
  const tip = active === null ? null : points[active];

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Scores over time">
        {[0, 0.5, 1].map((g) => (
          <g key={g}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(g)} y2={y(g)} stroke="rgb(148 163 214 / 0.14)" />
            <text x={PAD.left - 8} y={y(g) + 4} textAnchor="end" fontSize="11" fill="#7f88ab">
              {g * 100}%
            </text>
          </g>
        ))}
        <line
          x1={PAD.left}
          x2={W - PAD.right}
          y1={y(threshold)}
          y2={y(threshold)}
          stroke="#7f88ab"
          strokeDasharray="4 4"
        />
        <text x={W - PAD.right} y={y(threshold) - 6} textAnchor="end" fontSize="11" fill="#b4bcd8">
          {`Unlock ${Math.round(threshold * 100)}%`}
        </text>
        {points.length > 0 && (
          <>
            <text x={PAD.left} y={H - 8} fontSize="11" fill="#7f88ab">
              {fmtDate(points[0].date)}
            </text>
            {n > 1 && (
              <text x={W - PAD.right} y={H - 8} textAnchor="end" fontSize="11" fill="#7f88ab">
                {fmtDate(points[n - 1].date)}
              </text>
            )}
          </>
        )}

        {interviewPath && <path d={interviewPath} fill="none" stroke={SERIES.interview.color} strokeWidth="2" />}

        {points.map((p) => {
          const color = SERIES[p.kind]?.color || SERIES.interview.color;
          const lifted = active === p.i;
          return p.kind === 'warmup' ? (
            <rect
              key={p.i}
              x={p.cx - 5}
              y={p.cy - 5}
              width="10"
              height="10"
              rx="2"
              fill={color}
              stroke="#0a1024"
              strokeWidth="2"
              opacity={active === null || lifted ? 1 : 0.55}
            />
          ) : (
            <circle
              key={p.i}
              cx={p.cx}
              cy={p.cy}
              r={lifted ? 6 : 5}
              fill={color}
              stroke="#0a1024"
              strokeWidth="2"
              opacity={active === null || lifted ? 1 : 0.55}
            />
          );
        })}

        {/* Hit areas: larger than the marks, focusable for keyboard users. */}
        {points.map((p) => (
          <circle
            key={`hit-${p.i}`}
            cx={p.cx}
            cy={p.cy}
            r="14"
            fill="transparent"
            tabIndex={0}
            aria-label={`${SERIES[p.kind]?.label}, ${p.topic}, ${toPercent(p.score)}%, ${fmtDate(p.date)}`}
            onPointerEnter={() => setActive(p.i)}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(p.i)}
            onBlur={() => setActive(null)}
            className="cursor-pointer outline-none"
          />
        ))}
      </svg>

      {tip && (
        <div
          className="pointer-events-none absolute z-10 min-w-40 -translate-x-1/2 -translate-y-full rounded-lg border border-line bg-abyss/95 px-3 py-2 text-xs shadow-lg"
          style={{ left: `${(tip.cx / W) * 100}%`, top: `calc(${(tip.cy / H) * 100}% - 10px)` }}
        >
          <p className="font-display text-base font-semibold text-white">{toPercent(tip.score)}%</p>
          <p className="mt-0.5 flex items-center gap-1.5 text-soft">
            <span className="inline-block h-0.5 w-3" style={{ background: SERIES[tip.kind]?.color }} />
            {SERIES[tip.kind]?.label}
          </p>
          <p className="text-soft">{tip.topic}</p>
          {tip.tests_total ? (
            <p className="text-mute">
              Tests {tip.tests_passed}/{tip.tests_total}
            </p>
          ) : null}
          <p className="text-mute">{fmtDate(tip.date)}</p>
        </div>
      )}
    </div>
  );
}

function TimelineTable({ timeline }) {
  return (
    <div className="max-h-64 overflow-y-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-xs text-mute">
          <tr>
            <th className="py-2 pr-3 font-medium">Date</th>
            <th className="py-2 pr-3 font-medium">Type</th>
            <th className="py-2 pr-3 font-medium">Topic</th>
            <th className="py-2 pr-3 text-right font-medium">Score</th>
            <th className="py-2 text-right font-medium">Tests</th>
          </tr>
        </thead>
        <tbody className="text-soft">
          {[...timeline].reverse().map((e, i) => (
            <tr key={i} className="border-t border-line">
              <td className="py-2 pr-3">{fmtDate(e.date)}</td>
              <td className="py-2 pr-3">{SERIES[e.kind]?.label}</td>
              <td className="py-2 pr-3 text-ink">{e.topic}</td>
              <td className="py-2 pr-3 text-right font-mono text-white">{toPercent(e.score)}%</td>
              <td className="py-2 text-right font-mono">{e.tests_total ? `${e.tests_passed}/${e.tests_total}` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Trend({ value }) {
  if (value === null || value === undefined) return <span className="text-mute">—</span>;
  const pts = Math.round(value * 100);
  if (pts === 0) {
    return (
      <span className="inline-flex items-center gap-1 text-mute">
        <Minus size={14} aria-hidden="true" /> steady
      </span>
    );
  }
  const Up = pts > 0;
  const Icon = Up ? TrendingUp : TrendingDown;
  return (
    <span className={`inline-flex items-center gap-1 ${Up ? 'text-good' : 'text-bad'}`}>
      <Icon size={14} aria-hidden="true" />
      {Up ? '+' : ''}
      {pts} pts
    </span>
  );
}

function TopicTable({ topics, threshold }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-left text-sm">
        <thead className="text-xs text-mute">
          <tr>
            <th className="py-2 pr-3 font-medium">Topic</th>
            <th className="py-2 pr-3 text-right font-medium">Latest</th>
            <th className="py-2 pr-3 text-right font-medium">Best</th>
            <th className="py-2 pr-3 font-medium">Trend</th>
            <th className="py-2 pr-3 text-right font-medium">Interviews</th>
            <th className="py-2 font-medium">Warm-up</th>
          </tr>
        </thead>
        <tbody className="text-soft">
          {topics.map((t) => (
            <tr key={t.topic} className="border-t border-line">
              <td className="py-2.5 pr-3 font-medium text-ink">{t.topic}</td>
              <td className="py-2.5 pr-3 text-right font-mono text-white">
                {t.latest === null ? '—' : `${toPercent(t.latest)}%`}
              </td>
              <td className="py-2.5 pr-3 text-right font-mono">{t.best === null ? '—' : `${toPercent(t.best)}%`}</td>
              <td className="py-2.5 pr-3">
                <Trend value={t.trend} />
              </td>
              <td className="py-2.5 pr-3 text-right font-mono">{t.interviews}</td>
              <td className="py-2.5">
                {t.gated ? (
                  <span className={`inline-flex items-center gap-1 ${t.unlocked ? 'text-good' : 'text-warn'}`}>
                    {t.unlocked ? <Unlock size={13} aria-hidden="true" /> : <Lock size={13} aria-hidden="true" />}
                    {t.warmup_best === null ? 'not started' : `${toPercent(t.warmup_best)}%`}
                    <span className="sr-only">{t.unlocked ? 'unlocked' : `locked, needs ${toPercent(threshold)}%`}</span>
                  </span>
                ) : (
                  <span className="text-mute">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function NextStep({ step }) {
  if (!step) return null;
  const to =
    step.action === 'warmup'
      ? `/verified?topic=${encodeURIComponent(step.topic)}`
      : `/setup?topic=${encodeURIComponent(step.topic)}`;
  return (
    <div className="glass glow-border flex flex-col gap-4 p-6 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="flex items-center gap-2 text-sm font-semibold text-orchid">
          <Sparkles size={16} aria-hidden="true" />
          Suggested next step
        </p>
        <p className="mt-1.5 font-display text-xl font-semibold text-white">
          {step.action === 'warmup' ? 'Warm-up' : 'Mock interview'}: {step.topic}
        </p>
        <p className="mt-1 text-sm text-soft">{step.reason}</p>
      </div>
      <Button to={to} className="self-start sm:self-center">
        {step.action === 'warmup' ? 'Start warm-up' : 'Start interview'}
        <ArrowRight size={16} aria-hidden="true" />
      </Button>
    </div>
  );
}

function Stat({ label, value, hint }) {
  return (
    <div className="glass p-5">
      <p className="text-sm text-soft">{label}</p>
      <p className="mt-2 font-display text-3xl font-semibold text-white">{value}</p>
      {hint && <p className="mt-1 text-xs text-mute">{hint}</p>}
    </div>
  );
}

/** Progress over time: score chart, per-topic table and a suggested next step. */
export default function ProgressSection({ refreshKey = 0 }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [asTable, setAsTable] = useState(false);

  useEffect(() => {
    let alive = true;
    getProgress(USER_ID)
      .then((d) => {
        if (alive) {
          setData(d);
          setError(null);
        }
      })
      .catch((err) => alive && setError(err.message));
    return () => {
      alive = false;
    };
  }, [refreshKey]);

  const totals = data?.totals;
  const hasHistory = Boolean(data?.timeline?.length);
  const pct = (v) => (v === null || v === undefined ? '—' : `${toPercent(v)}%`);
  const trendHint = useMemo(() => {
    const t = totals?.trend;
    if (t === null || t === undefined) return 'Needs two or more interviews';
    const pts = Math.round(t * 100);
    return pts === 0 ? 'Steady recently' : `${pts > 0 ? '+' : ''}${pts} pts recently`;
  }, [totals]);

  if (error) {
    return (
      <p role="status" className="glass p-4 text-sm text-mute">
        Progress isn’t available right now: {error}
      </p>
    );
  }
  if (!data) return <div className="skeleton h-40 w-full" aria-hidden="true" />;

  return (
    <section aria-labelledby="progress-heading" className="space-y-6">
      <h2 id="progress-heading" className="font-display text-2xl font-semibold text-white">
        Your progress
      </h2>

      <NextStep step={data.next_step} />

      {hasHistory && (
        <>
          <div className="grid gap-4 sm:grid-cols-4">
            <Stat label="Mock interviews" value={totals.interviews} hint={`${totals.warmups} warm-ups`} />
            <Stat label="Average score" value={pct(totals.average_score)} hint="Last 10 interviews" />
            <Stat label="Best score" value={pct(totals.best_score)} hint={trendHint} />
            <Stat label="Hidden tests passed" value={pct(totals.tests_pass_rate)} hint="Across all coding rounds" />
          </div>

          <div className="glass p-6">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-display text-lg font-semibold text-white">Scores over time</h3>
              <div className="flex items-center gap-4">
                {!asTable && <Legend />}
                <button
                  type="button"
                  onClick={() => setAsTable((v) => !v)}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-cyan hover:text-white cursor-pointer"
                  aria-pressed={asTable}
                >
                  <Table2 size={14} aria-hidden="true" />
                  {asTable ? 'Show chart' : 'Show table'}
                </button>
              </div>
            </div>
            {asTable ? (
              <TimelineTable timeline={data.timeline} />
            ) : (
              <ScoreTimeline timeline={data.timeline} threshold={data.threshold} />
            )}
          </div>

          <div className="glass p-6">
            <h3 className="mb-3 font-display text-lg font-semibold text-white">By topic</h3>
            <TopicTable topics={data.topics} threshold={data.threshold} />
          </div>
        </>
      )}
    </section>
  );
}
