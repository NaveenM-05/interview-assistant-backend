import { Volume2 } from 'lucide-react';

const shortName = (v) =>
  v.name
    .replace(/^Microsoft /, '')
    .replace(/ Online \(Natural\)/, ' (natural)')
    .replace(/ - English \(([^)]+)\)/, ', $1');

// Interviewer voice: the best voice is picked automatically; this lets the candidate change it.
export default function VoicePicker({ voices, voice, onChoose, isNatural }) {
  if (!voices?.length) return null;
  return (
    <div className="flex items-center gap-1.5">
      <label htmlFor="interviewer-voice" className="inline-flex items-center gap-1 text-xs text-mute">
        <Volume2 size={14} aria-hidden="true" />
        Voice
      </label>
      <select
        id="interviewer-voice"
        value={voice?.voiceURI || ''}
        onChange={(e) => onChoose(e.target.value)}
        title={isNatural ? 'Natural-sounding voice' : 'For the most natural voices, open this site in Microsoft Edge'}
        className="max-w-48 cursor-pointer truncate rounded-lg border border-line bg-white/[0.04] px-2 py-1.5 text-xs text-ink outline-none hover:text-white focus-visible:ring-2 focus-visible:ring-cyan"
      >
        {voices.map((v) => (
          <option key={v.voiceURI} value={v.voiceURI} className="bg-abyss text-ink">
            {shortName(v)}
          </option>
        ))}
      </select>
    </div>
  );
}
