// Code editor languages. Hidden tests run for Python and JavaScript (when the
// server has Node.js); Java and C++ answers are scored from the explanation and
// the code itself.
export const LANGUAGES = [
  { id: 'python', label: 'Python', monaco: 'python', tests: true },
  { id: 'javascript', label: 'JavaScript', monaco: 'javascript', tests: true },
  { id: 'java', label: 'Java', monaco: 'java', tests: false },
  { id: 'cpp', label: 'C++', monaco: 'cpp', tests: false },
];

export const languageInfo = (id) => LANGUAGES.find((l) => l.id === id) || LANGUAGES[0];

const camel = (name) => (name || 'solve').replace(/_([a-z0-9])/g, (_, c) => c.toUpperCase());

/** The function the hidden tests call, written the way each language names it. */
export function functionLabel(language, suite) {
  if (suite?.status !== 'ready') return null;
  const params = (suite.params || []).join(', ');
  if (language === 'python') return suite.signature;
  if (language === 'javascript') return `function ${camel(suite.function_name)}(${params})`;
  return `${camel(suite.function_name)}(${params})`;
}

/** Starter code for a language; uses the tested function's name once the tests are ready. */
export function starterFor(language, suite, pythonFallback) {
  const ready = suite?.status === 'ready';
  const notes = ready ? suite.notes || [] : [];
  const params = ready ? (suite.params || []).join(', ') : '';
  const name = ready ? suite.function_name : null;
  switch (language) {
    case 'javascript':
      return `${notes.map((n) => `// ${n}\n`).join('')}function ${camel(name)}(${params}) {\n  // Write your solution here\n}\n`;
    case 'java':
      return name
        ? `class Solution {\n    // Write a method named ${camel(name)}(${params}) here\n}\n`
        : 'class Solution {\n    // Write your solution here\n}\n';
    case 'cpp':
      return `#include <bits/stdc++.h>\nusing namespace std;\n\n${
        name ? `// Write a function named ${name}(${params}) here\n` : '// Write your solution here\n'
      }`;
    default:
      return ready
        ? `${notes.map((n) => `# ${n}\n`).join('')}${suite.signature}\n    # Write your solution here\n    pass\n`
        : pythonFallback;
  }
}
