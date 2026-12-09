// Tailwind styles for ReactMarkdown output, shared by the interview components.
export const markdownComponents = {
  p: ({ children }) => <p className="mb-2 last:mb-0 leading-relaxed">{children}</p>,
  strong: ({ children }) => <strong className="font-semibold text-white">{children}</strong>,
  em: ({ children }) => <em className="italic text-soft">{children}</em>,
  ul: ({ children }) => <ul className="mb-2 list-disc space-y-1 pl-5 last:mb-0">{children}</ul>,
  ol: ({ children }) => <ol className="mb-2 list-decimal space-y-1 pl-5 last:mb-0">{children}</ol>,
  li: ({ children }) => <li className="leading-relaxed">{children}</li>,
  code: ({ className, children, ...props }) => {
    const isBlock = Boolean(className);
    if (isBlock) {
      return (
        <code className={`${className || ''} font-mono text-xs text-soft`} {...props}>
          {children}
        </code>
      );
    }
    return (
      <code
        className="rounded-md border border-white/10 bg-white/[0.08] px-1.5 py-0.5 font-mono text-xs text-cyan"
        {...props}
      >
        {children}
      </code>
    );
  },
  pre: ({ children }) => (
    <pre className="my-2 overflow-x-auto rounded-xl border border-line bg-void/80 p-3 font-mono text-xs text-soft">
      {children}
    </pre>
  ),
};
