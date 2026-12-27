import type { ReactNode } from 'react'

/** The little Markdown Genie uses: bold, and lists written line by line. */
export function Text({ children }: { children: string }) {
  return children
    .trim()
    .split(/\n{2,}/)
    .map((block, i) => (
      <p key={i}>
        {block.split('\n').map((line, j) => (
          <span key={j} className="line">
            {bold(line)}
          </span>
        ))}
      </p>
    ))
}

function bold(line: string): ReactNode[] {
  return line.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? <b key={i}>{part}</b> : part))
}
