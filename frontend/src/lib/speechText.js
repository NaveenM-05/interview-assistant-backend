// Turns on-screen text (Markdown, code, Big-O, LaTeX, symbols) into plain spoken
// English for text-to-speech. The screen keeps the formatted version.

const SUP = { 2: 'squared', 3: 'cubed' };

// "n log n" / "N^2" / "m * n" inside a Big-O, read the way a person would say it.
function speakMath(expr) {
  return expr
    .replace(/\\log/g, 'log')
    .replace(/\^\s*\{?\s*(\d+)\s*\}?/g, (_, d) => ` ${SUP[d] || `to the power ${d}`}`)
    .replace(/\^\s*\{?\s*([a-z])\s*\}?/gi, ' to the power $1')
    .replace(/[*×·]|\\times|\\cdot/g, ' times ')
    .replace(/\+/g, ' plus ')
    .replace(/\//g, ' divided by ')
    .replace(/\b([A-Z])\b/g, (c) => c.toLowerCase())
    .replace(/\s+/g, ' ')
    .trim();
}

export function toSpeech(input) {
  if (!input) return '';
  let s = String(input);

  // Code blocks are for reading on screen, not listening.
  s = s.replace(/```[\s\S]*?```/g, ' The code is shown on your screen. ');
  s = s.replace(/```[\s\S]*$/g, ' The code is shown on your screen. '); // unclosed block while streaming

  // LaTeX wrappers and common commands
  s = s.replace(/\$\$?([^$]+?)\$\$?/g, '$1').replace(/\\[()[\]]/g, ' ');
  s = s.replace(/\\(?:text|mathrm|mathbf|mathit|operatorname)\s*\{([^}]*)\}/g, '$1');
  s = s.replace(/\\leq?\b/g, ' less than or equal to ').replace(/\\geq?\b/g, ' greater than or equal to ');
  s = s.replace(/\\neq?\b/g, ' not equal to ').replace(/\\sqrt\s*\{([^}]*)\}/g, ' square root of $1 ');

  // Big-O / Theta / Omega: "O(n log n)" -> "big O of n log n"
  s = s.replace(/(?<![A-Za-z])(?:O|Θ|Ω|Theta|Omega)\s*\(\s*([^()]*(?:\([^()]*\)[^()]*)*)\s*\)/g, (m, inner) => {
    const name = m.startsWith('Θ') || m.startsWith('Theta') ? 'theta of'
      : m.startsWith('Ω') || m.startsWith('Omega') ? 'omega of' : 'big O of';
    return ` ${name} ${speakMath(inner)} `;
  });

  // Markdown
  s = s.replace(/!\[[^\]]*\]\([^)]*\)/g, ' ');                       // images
  s = s.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');                      // links -> their text
  s = s.replace(/https?:\/\/\S+/g, ' ');                              // bare URLs
  s = s.replace(/`([^`]*)`/g, (_, c) => c.replace(/\(\s*\)/g, '').replace(/^\./, '')); // inline code: keep words, drop "()"
  s = s.replace(/^\s{0,3}#{1,6}\s*/gm, '');                           // headings
  s = s.replace(/^\s*>\s?/gm, '');                                    // quotes
  s = s.replace(/^\s*(?:[-*+•]|\d+[.)])\s+/gm, '');                   // bullets / numbered lists
  s = s.replace(/^\s*\|?\s*:?-{3,}.*$/gm, '');                        // table separator rows
  s = s.replace(/(\*\*|__)(.*?)\1/g, '$2').replace(/(\*|_)(\S(?:.*?\S)?)\1/g, '$2'); // bold / italic

  // Symbols people say as words
  s = s.replace(/<=|≤/g, ' less than or equal to ').replace(/>=|≥/g, ' greater than or equal to ');
  s = s.replace(/!==?|≠/g, ' not equal to ').replace(/===?/g, ' equals ');
  s = s.replace(/->|=>|→/g, ' to ').replace(/&&/g, ' and ').replace(/\|\|/g, ' or ');
  s = s.replace(/\bvs\.?(?=\s)/gi, 'versus');
  s = s.replace(/(\d)\s*%/g, '$1 percent').replace(/\s&\s/g, ' and ');
  s = s.replace(/\be\.g\.,?/gi, 'for example,').replace(/\bi\.e\.,?/gi, 'that is,').replace(/\betc\./gi, 'and so on.');
  s = s.replace(/\b([A-Za-z_]\w*)\.([A-Za-z_]\w*)/g, '$1 dot $2');    // t.lower -> t dot lower (not 18.6)
  s = s.replace(/\b(\w+)_(\w+)\b/g, (m) => m.replace(/_/g, ' '));     // snake_case -> words

  // Drop everything else that would be read out as a symbol
  s = s.replace(/(^|[^A-Za-z])['‘’]|['‘’](?=[^A-Za-z]|$)/g, '$1');  // quotes, but keep don't / it's
  s = s.replace(/["“”`\\{}[\]()<>|*#~^=_@$]/g, ' ');

  // Line breaks become pauses
  s = s.replace(/([^.!?:;,\s])\s*\n+/g, '$1. ').replace(/\n+/g, ' ');
  s = s.replace(/\s+([.,!?;:])/g, '$1').replace(/([.,!?;:]){2,}/g, '$1').replace(/\s{2,}/g, ' ');
  return s.trim();
}

// Chrome stops long utterances after ~15 s, so speak sentence by sentence.
export function toSpeechChunks(input, max = 220) {
  const text = toSpeech(input);
  if (!text) return [];
  const sentences = text.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [text];
  const chunks = [];
  let cur = '';
  for (const sRaw of sentences) {
    const sent = sRaw.trim();
    if (!sent) continue;
    if ((cur + ' ' + sent).trim().length > max && cur) {
      chunks.push(cur.trim());
      cur = sent;
    } else {
      cur = `${cur} ${sent}`;
    }
  }
  if (cur.trim()) chunks.push(cur.trim());
  return chunks;
}
