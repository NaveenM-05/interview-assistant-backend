import { useCallback, useEffect, useState } from 'react';
import { toSpeechChunks } from '../lib/speechText';

const STORAGE_KEY = 'interviewai.voice';
const hasSynthesis = () => typeof window !== 'undefined' && 'speechSynthesis' in window;

// Neural voices sound human; the old desktop voices (David, Zira, eSpeak) sound robotic.
const NEURAL = /natural|neural|online|premium|enhanced|siri/i;
const ROBOTIC = /\b(david|zira|mark|hazel|george|susan|espeak|microsoft (sam|mike|mary))\b/i;
const FAVOURITES = /\b(ava|andrew|emma|brian|aria|jenny|guy|sonia|ryan|libby|neerja|prabhat|samantha|daniel|karen)\b/i;

function scoreVoice(v) {
  let s = 0;
  if (NEURAL.test(v.name)) s += 100;
  if (/^Google /.test(v.name)) s += 60;
  if (FAVOURITES.test(v.name)) s += 10;
  if (/^en-(US|GB)/i.test(v.lang)) s += 8;
  else if (/^en-(IN|AU|IE|CA)/i.test(v.lang)) s += 5;
  if (ROBOTIC.test(v.name) && !NEURAL.test(v.name)) s -= 60;
  if (v.localService === false) s += 2; // cloud voices are usually the higher-quality ones
  return s;
}

const isNeural = (v) => Boolean(v) && (NEURAL.test(v.name) || /^Google /.test(v.name));

/** English voices this browser offers, best first. */
function rankedVoices() {
  if (!hasSynthesis()) return [];
  return window.speechSynthesis
    .getVoices()
    .filter((v) => /^en(-|_|$)/i.test(v.lang))
    .sort((a, b) => scoreVoice(b) - scoreVoice(a) || a.name.localeCompare(b.name));
}

function savedVoiceURI() {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function saveVoiceURI(uri) {
  try {
    window.localStorage.setItem(STORAGE_KEY, uri);
  } catch {
    /* storage unavailable: the choice lasts for this page only */
  }
}

/**
 * Text-to-speech for the AI interviewer, using the most natural voice the
 * browser has (Edge's "Natural" voices are the best; Chrome's Google voices next).
 * The candidate can pick another voice; the choice is remembered in this browser.
 */
export function useVoice() {
  const [voices, setVoices] = useState(rankedVoices);
  const [voiceURI, setVoiceURI] = useState(savedVoiceURI);

  useEffect(() => {
    if (!hasSynthesis()) return undefined;
    // Voices load asynchronously in most browsers.
    const update = () => setVoices(rankedVoices());
    window.speechSynthesis.addEventListener('voiceschanged', update);
    const timer = setTimeout(update, 250);
    return () => {
      clearTimeout(timer);
      window.speechSynthesis.removeEventListener('voiceschanged', update);
      window.speechSynthesis.cancel();
    };
  }, []);

  const voice = voices.find((v) => v.voiceURI === voiceURI) || voices[0] || null;

  const speakWith = useCallback((text, chosen) => {
    if (!text || !hasSynthesis()) return;
    // Read a clean, spoken version: no Markdown, symbols or code; Big-O said in words.
    const parts = toSpeechChunks(text);
    if (parts.length === 0) return;
    try {
      window.speechSynthesis.cancel();
      // One utterance per sentence group: Chrome cuts off long utterances.
      parts.forEach((part) => {
        const utterance = new SpeechSynthesisUtterance(part);
        if (chosen) {
          utterance.voice = chosen;
          utterance.lang = chosen.lang;
        }
        utterance.pitch = 1.0;
        // Neural voices already have natural pacing; older voices sound better slightly slower.
        utterance.rate = isNeural(chosen) ? 1.0 : 0.92;
        window.speechSynthesis.speak(utterance);
      });
    } catch (err) {
      console.error('TTS synthesis failed:', err);
    }
  }, []);

  const speak = useCallback((text) => speakWith(text, voice), [speakWith, voice]);

  const chooseVoice = useCallback(
    (uri) => {
      setVoiceURI(uri);
      saveVoiceURI(uri);
      const chosen = voices.find((v) => v.voiceURI === uri);
      speakWith('Hi, I will be your interviewer today. Take your time, and think out loud.', chosen);
    },
    [voices, speakWith],
  );

  const cancel = useCallback(() => {
    if (hasSynthesis()) window.speechSynthesis.cancel();
  }, []);

  return {
    speak,
    cancel,
    voices,
    voice,
    chooseVoice,
    isNatural: isNeural(voice),
  };
}
