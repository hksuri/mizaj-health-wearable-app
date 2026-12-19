import type { ReactNode } from "react";

const INLINE =
  /(\*\*[^*]+?\*\*|__[^_]+?__|`[^`]+?`|\*[^*\n]+?\*|_[^_\n]+?_)/g;

export function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  let i = 0;
  for (const match of text.matchAll(INLINE)) {
    const start = match.index ?? 0;
    if (start > last) nodes.push(text.slice(last, start));
    const token = match[0];
    const key = `${keyPrefix}-${i++}`;
    if (token.startsWith("**") || token.startsWith("__")) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("`")) {
      nodes.push(
        <code
          key={key}
          className="rounded px-1 font-[family-name:var(--font-mono)] text-[0.92em]"
        >
          {token.slice(1, -1)}
        </code>,
      );
    } else {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    }
    last = start + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function isListItem(line: string): boolean {
  return /^\s*(?:[-*]|\d+\.)\s+/.test(line);
}

function listItemText(line: string): string {
  return line.replace(/^\s*(?:[-*]|\d+\.)\s+/, "");
}

export function MarkdownMessage({ text }: { text: string }) {
  const blocks = text.replace(/\r\n/g, "\n").split(/\n{2,}/);
  return (
    <div className="chat-md">
      {blocks.map((block, blockIndex) => {
        const lines = block.split("\n").filter((line) => line.length > 0);
        if (lines.length === 0) return null;
        if (lines.every(isListItem)) {
          const ordered = /^\s*\d+\.\s+/.test(lines[0] ?? "");
          const List = ordered ? "ol" : "ul";
          return (
            <List key={blockIndex}>
              {lines.map((line, lineIndex) => (
                <li key={lineIndex}>
                  {renderInline(listItemText(line), `${blockIndex}-${lineIndex}`)}
                </li>
              ))}
            </List>
          );
        }
        const heading = /^(#{1,3})\s+(.*)$/.exec(lines[0] ?? "");
        if (heading && lines.length === 1) {
          const Tag = heading[1].length === 1 ? "h3" : heading[1].length === 2 ? "h4" : "h5";
          return <Tag key={blockIndex}>{renderInline(heading[2], `${blockIndex}`)}</Tag>;
        }
        return (
          <p key={blockIndex}>
            {lines.map((line, lineIndex) => (
              <span key={lineIndex}>
                {lineIndex > 0 ? <br /> : null}
                {renderInline(line, `${blockIndex}-${lineIndex}`)}
              </span>
            ))}
          </p>
        );
      })}
    </div>
  );
}
