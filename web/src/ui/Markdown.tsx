import type { ReactNode } from "react";

const TOKEN = /(\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g;

function safeHref(href: string): string | undefined {
  const value = href.trim();
  if (/^(https?:|mailto:)/i.test(value)) return value;
  if (value.startsWith("/") || value.startsWith("#")) return value;
  return undefined;
}

function inline(text: string, base: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let last = 0;
  let index = 0;
  for (const match of text.matchAll(TOKEN)) {
    const start = match.index ?? 0;
    if (start > last) nodes.push(text.slice(last, start));
    const token = match[0];
    const key = `${base}-${index}`;
    if (token.startsWith("**")) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("[")) {
      const split = token.indexOf("](");
      const label = token.slice(1, split);
      const href = safeHref(token.slice(split + 2, -1));
      if (href) {
        nodes.push(
          <a key={key} href={href} target={href.startsWith("#") ? undefined : "_blank"} rel="noreferrer">
            {label}
          </a>,
        );
      } else {
        nodes.push(label);
      }
    } else {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    }
    last = start + token.length;
    index += 1;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

export function Markdown({ text, className }: { text: string; className?: string }) {
  const blocks: ReactNode[] = [];
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let paragraph: string[] = [];
  let key = 0;

  const flush = () => {
    if (paragraph.length === 0) return;
    const value = paragraph.join(" ").trim();
    if (value) blocks.push(<p key={`p-${key}`}>{inline(value, `p-${key}`)}</p>);
    paragraph = [];
    key += 1;
  };

  for (let position = 0; position < lines.length; position += 1) {
    const line = lines[position];
    const trimmed = line.trim();
    if (!trimmed) {
      flush();
      continue;
    }
    const heading = /^(#{1,3})\s+(.*)$/.exec(trimmed);
    if (heading) {
      flush();
      const level = heading[1].length;
      const content = inline(heading[2], `h-${key}`);
      if (level === 1) blocks.push(<h1 key={`h-${key}`}>{content}</h1>);
      else if (level === 2) blocks.push(<h2 key={`h-${key}`}>{content}</h2>);
      else blocks.push(<h3 key={`h-${key}`}>{content}</h3>);
      key += 1;
      continue;
    }
    if (/^[-*]\s+/.test(trimmed)) {
      flush();
      const items: string[] = [];
      while (position < lines.length && /^[-*]\s+/.test(lines[position].trim())) {
        items.push(lines[position].trim().replace(/^[-*]\s+/, ""));
        position += 1;
      }
      position -= 1;
      blocks.push(
        <ul key={`ul-${key}`}>
          {items.map((item, itemIndex) => (
            <li key={`li-${key}-${itemIndex}`}>{inline(item, `li-${key}-${itemIndex}`)}</li>
          ))}
        </ul>,
      );
      key += 1;
      continue;
    }
    paragraph.push(trimmed);
  }
  flush();

  return <div className={["md", className].filter(Boolean).join(" ")}>{blocks}</div>;
}
