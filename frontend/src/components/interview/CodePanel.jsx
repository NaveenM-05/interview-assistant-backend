import { useCallback, useEffect, useRef, useState } from 'react';
import { DiffEditor, Editor } from '@monaco-editor/react';
import { ArrowLeft, Check, Code2, Copy, FlaskConical, GitCompareArrows, Lightbulb, Loader2, Play } from 'lucide-react';
import { LANGUAGES, functionLabel, languageInfo } from '../../lib/languages';
import { NAVY_THEME, defineNavyTheme } from '../../lib/monacoTheme';
import TestResults from './TestResults';

const DEBOUNCE_MS = 300;

const loading = (
  <div className="grid h-full place-items-center text-sm text-mute">
    <span className="inline-flex items-center gap-2">
      <Loader2 size={16} className="animate-spin text-cyan" aria-hidden="true" />
      Loading editor…
    </span>
  </div>
);

function SuiteBanner({ suite, language, canRun }) {
  if (!suite || suite.status === 'off') return null;
  const info = languageInfo(language);
  if (suite.status === 'pending') {
    return (
      <p className="flex items-center gap-2 border-b border-line px-5 py-2.5 text-xs text-mute">
        <Loader2 size={13} className="animate-spin text-cyan" aria-hidden="true" />
        Preparing hidden test cases…
      </p>
    );
  }
  if (suite.status !== 'ready') {
    return (
      <p className="border-b border-line px-5 py-2.5 text-xs text-mute">
        Hidden tests aren’t available for this question, so you’ll be scored on your explanation.
      </p>
    );
  }
  return (
    <p className="border-b border-line px-5 py-2.5 text-xs text-soft">
      Write <code className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-cyan">{functionLabel(language, suite)}</code>
      <span className="ml-1.5">
        {canRun
          ? `· checked on ${suite.examples.length} examples and ${suite.hidden_count} hidden tests`
          : `· hidden tests run for Python and JavaScript; ${info.label} is scored from your explanation and code`}
      </span>
    </p>
  );
}

/**
 * Monaco editor for the live interview.
 *  - onCodeChange(value): called on every keystroke (the parent keeps its code ref current)
 *  - onChange(value): debounced state update
 *  - starter: replaces the editor content once, if the candidate hasn't typed yet
 */
export default function CodePanel({
  code,
  initialCode,
  onCodeChange,
  onChange,
  optimalCode,
  onBackToEditor,
  starter,
  starterFor,
  language = 'python',
  onLanguageChange,
  canRunTests,
  suite,
  testRun,
  isRunningTests,
  testRunError,
  onRunTests,
}) {
  const showingDiff = Boolean(optimalCode);
  const editorRef = useRef(null);
  const diffEditorRef = useRef(null);
  const debounceTimerRef = useRef(null);
  const starterRef = useRef(starter);
  // Code typed per language, and the starter texts that count as "nothing typed yet".
  const draftsRef = useRef({});
  const pristineRef = useRef(new Set([(initialCode || '').trim()]));
  const monacoLanguage = languageInfo(language).monaco;
  // After the evaluation: show the optimal solution on its own, or compared with the candidate's code.
  const [solutionView, setSolutionView] = useState('solution');
  const [copied, setCopied] = useState(false);

  const copySolution = async () => {
    try {
      await navigator.clipboard.writeText(optimalCode);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  const handleEditorChange = useCallback(
    (val) => {
      const nextValue = val ?? '';
      onCodeChange?.(nextValue);
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
      }
      debounceTimerRef.current = setTimeout(() => {
        onChange?.(nextValue);
      }, DEBOUNCE_MS);
    },
    [onCodeChange, onChange],
  );

  // Swap in the starter (matching the tested function) if the editor still holds the generic template.
  const applyStarter = useCallback(
    (editor) => {
      const next = starterRef.current;
      if (!editor || !next) return;
      const current = editor.getValue();
      if (pristineRef.current.has(current.trim()) && current !== next) {
        pristineRef.current.add(next.trim());
        editor.setValue(next);
      }
    },
    [],
  );

  const switchLanguage = (next) => {
    if (next === language) return;
    const editor = editorRef.current;
    const current = editor ? editor.getValue() : code;
    draftsRef.current[language] = current;
    let value = draftsRef.current[next];
    if (value === undefined) {
      value = starterFor ? starterFor(next) : '';
      pristineRef.current.add(value.trim());
    }
    onLanguageChange?.(next);
    if (editor) editor.setValue(value);
    onCodeChange?.(value);
    onChange?.(value);
  };

  useEffect(() => {
    starterRef.current = starter;
    applyStarter(editorRef.current);
  }, [starter, applyStarter]);

  // Dispose active Monaco Editor / DiffEditor instances when toggling diff mode or unmounting
  useEffect(() => {
    return () => {
      if (debounceTimerRef.current) {
        clearTimeout(debounceTimerRef.current);
        debounceTimerRef.current = null;
      }
      if (editorRef.current) {
        editorRef.current.dispose();
        editorRef.current = null;
      }
      if (diffEditorRef.current) {
        diffEditorRef.current.dispose();
        diffEditorRef.current = null;
      }
    };
  }, [showingDiff]);

  const canRun = suite?.status === 'ready' && !showingDiff && canRunTests;

  return (
    <section aria-label="Code editor" className="glass flex min-h-0 flex-col overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3.5">
        <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
          {showingDiff ? (
            <>
              <Lightbulb size={16} className="text-good" aria-hidden="true" />
              Optimal solution
              <span className="rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] text-mute">
                {languageInfo(language).label}
              </span>
            </>
          ) : (
            <>
              <Code2 size={16} className="text-cyan" aria-hidden="true" />
              Live code editor
              <label className="sr-only" htmlFor="editor-language">
                Language
              </label>
              <select
                id="editor-language"
                value={language}
                onChange={(e) => switchLanguage(e.target.value)}
                className="cursor-pointer rounded bg-white/[0.06] px-1.5 py-0.5 font-mono text-[11px] text-soft outline-none hover:text-white focus-visible:ring-2 focus-visible:ring-cyan"
              >
                {LANGUAGES.map((l) => (
                  <option key={l.id} value={l.id} className="bg-abyss text-ink">
                    {l.label}
                  </option>
                ))}
              </select>
            </>
          )}
        </h2>
        {showingDiff ? (
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={copySolution}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-soft hover:text-white cursor-pointer"
            >
              {copied ? <Check size={14} className="text-good" aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
              {copied ? 'Copied' : 'Copy'}
            </button>
            <button
              type="button"
              onClick={onBackToEditor}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-cyan hover:text-white cursor-pointer"
            >
              <ArrowLeft size={14} aria-hidden="true" />
              Back to editor
            </button>
          </div>
        ) : (
          canRun && (
            <button
              type="button"
              onClick={onRunTests}
              disabled={isRunningTests}
              className="inline-flex items-center gap-1.5 rounded-lg bg-good/15 px-3 py-1.5 text-xs font-semibold text-good transition hover:bg-good/25 disabled:cursor-not-allowed disabled:opacity-60 cursor-pointer"
            >
              {isRunningTests ? (
                <Loader2 size={14} className="animate-spin" aria-hidden="true" />
              ) : (
                <Play size={14} aria-hidden="true" />
              )}
              {isRunningTests ? 'Running…' : 'Run tests'}
            </button>
          )
        )}
      </div>

      {!showingDiff && <SuiteBanner suite={suite} language={language} canRun={canRunTests} />}
      {showingDiff && (
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-2">
          <div role="tablist" aria-label="Solution view" className="inline-flex rounded-lg bg-white/[0.04] p-0.5 text-xs">
            {[
              ['solution', 'Optimal solution', Lightbulb],
              ['compare', 'Compare with your code', GitCompareArrows],
            ].map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={solutionView === id}
                onClick={() => setSolutionView(id)}
                className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 font-semibold transition cursor-pointer ${
                  solutionView === id ? 'bg-electric/25 text-white' : 'text-mute hover:text-soft'
                }`}
              >
                <Icon size={13} aria-hidden="true" />
                {label}
              </button>
            ))}
          </div>
          {solutionView === 'compare' && (
            <p className="hidden gap-4 text-[11px] text-mute sm:flex">
              <span>
                <span className="mr-1 inline-block h-2 w-2 rounded-sm bg-bad/70" aria-hidden="true" />
                Left: your code
              </span>
              <span>
                <span className="mr-1 inline-block h-2 w-2 rounded-sm bg-good/70" aria-hidden="true" />
                Right: optimal
              </span>
            </p>
          )}
        </div>
      )}

      <div className="h-[30rem] w-full bg-[#080D1F] lg:h-[37.5rem]">
        {/* Both views stay mounted (hidden with CSS) so Monaco's diff editor is never torn down mid-switch. */}
        {showingDiff ? (
          <>
            <div className={solutionView === 'solution' ? 'h-full' : 'hidden'}>
              <Editor
                height="100%"
                language={monacoLanguage}
                theme={NAVY_THEME}
                beforeMount={defineNavyTheme}
                value={optimalCode}
                loading={loading}
                options={{
                  readOnly: true,
                  domReadOnly: true,
                  wordWrap: 'on',
                  wrappingIndent: 'indent',
                  minimap: { enabled: false },
                  fontSize: 14,
                  lineHeight: 22,
                  fontFamily: 'JetBrains Mono, ui-monospace, monospace',
                  fontLigatures: true,
                  scrollBeyondLastLine: false,
                  automaticLayout: true,
                  padding: { top: 16, bottom: 16 },
                  renderLineHighlight: 'none',
                  folding: false,
                }}
              />
            </div>
            <div className={solutionView === 'compare' ? 'h-full' : 'hidden'}>
              <DiffEditor
                height="100%"
                language={monacoLanguage}
                theme={NAVY_THEME}
                beforeMount={defineNavyTheme}
                onMount={(editor) => {
                  diffEditorRef.current = editor;
                }}
                original={code}
                modified={optimalCode}
                loading={loading}
                options={{
                  readOnly: true,
                  renderSideBySide: true,
                  useInlineViewWhenSpaceIsLimited: false,
                  enableSplitViewResizing: true,
                  ignoreTrimWhitespace: true,
                  renderOverviewRuler: false,
                  diffWordWrap: 'on',
                  wordWrap: 'on',
                  minimap: { enabled: false },
                  fontSize: 13,
                  fontFamily: 'JetBrains Mono, ui-monospace, monospace',
                  scrollBeyondLastLine: false,
                  automaticLayout: true,
                }}
              />
            </div>
          </>
        ) : (
          <Editor
            height="100%"
            language={monacoLanguage}
            theme={NAVY_THEME}
            beforeMount={defineNavyTheme}
            onMount={(editor) => {
              editorRef.current = editor;
              applyStarter(editor);
            }}
            defaultValue={code}
            onChange={handleEditorChange}
            loading={loading}
            options={{
              minimap: { enabled: false },
              fontSize: 14,
              fontFamily: 'JetBrains Mono, ui-monospace, monospace',
              fontLigatures: true,
              scrollBeyondLastLine: false,
              automaticLayout: true,
              tabSize: 4,
              padding: { top: 16 },
              smoothScrolling: true,
              cursorBlinking: 'smooth',
            }}
          />
        )}
      </div>

      {!showingDiff && testRunError && (
        <p role="alert" className="flex items-center gap-2 border-t border-line px-5 py-3 text-xs text-bad">
          <FlaskConical size={14} aria-hidden="true" />
          {testRunError}
        </p>
      )}
      {!showingDiff && <TestResults run={testRun} />}
    </section>
  );
}
