import { useCallback, useEffect, useState } from 'react';
import { getLanguages, getTestSuite, runTests } from '../lib/api';

const POLL_MS = 3000;
const MAX_POLLS = 40; // about two minutes

/**
 * Hidden test cases for a DSA session. The backend builds them in the background
 * after the question is generated, so poll until they are ready (or unavailable).
 */
export function useTestSuite(sessionId, enabled = true) {
  const [suite, setSuite] = useState({ status: enabled ? 'pending' : 'off' });
  const [run, setRun] = useState(null);
  const [isRunning, setIsRunning] = useState(false);
  const [runError, setRunError] = useState(null);
  // Which languages this server can run tests for (JavaScript needs Node.js on the server).
  const [runnable, setRunnable] = useState({ python: true, javascript: true, java: false, cpp: false });

  useEffect(() => {
    if (!enabled) return undefined;
    let alive = true;
    getLanguages()
      .then((langs) => {
        if (!alive) return;
        setRunnable(Object.fromEntries(Object.entries(langs).map(([id, info]) => [id, Boolean(info.tests)])));
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [enabled]);

  useEffect(() => {
    if (!enabled || !sessionId) return undefined;
    let alive = true;
    let polls = 0;
    let timer = null;

    const poll = async () => {
      polls += 1;
      try {
        const data = await getTestSuite(sessionId);
        if (!alive) return;
        if (data.status === 'pending' && polls < MAX_POLLS) {
          timer = setTimeout(poll, POLL_MS);
          return;
        }
        setSuite(data.status === 'pending' ? { status: 'unavailable', reason: 'Tests took too long to prepare.' } : data);
      } catch (err) {
        if (!alive) return;
        if (polls < 3) {
          timer = setTimeout(poll, POLL_MS);
        } else {
          setSuite({ status: 'unavailable', reason: err.message });
        }
      }
    };
    poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [sessionId, enabled]);

  const runOn = useCallback(
    async (code, language = 'python') => {
      setIsRunning(true);
      setRunError(null);
      try {
        setRun(await runTests(sessionId, code, language));
      } catch (err) {
        setRunError(err.message);
      } finally {
        setIsRunning(false);
      }
    },
    [sessionId],
  );

  const clearRun = useCallback(() => {
    setRun(null);
    setRunError(null);
  }, []);

  return { suite, run, isRunning, runError, runTests: runOn, clearRun, runnable };
}
