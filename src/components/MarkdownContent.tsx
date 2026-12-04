import { useMemo } from "react";
import type React from "react";
import type { MarkdownBlock } from "../ui-types";

export function MarkdownContent({ content, highlight = "" }: { content: string; highlight?: string }) {
  const blocks = useMemo(() => parseMarkdownBlocks(content), [content]);
  const highlightText = highlight.trim();
  if (blocks.length === 0) {
    return <span>暂无内容。</span>;
  }
  return (
    <>
      {blocks.map((block, index) => {
        switch (block.type) {
          case "heading": {
            const Heading = `h${Math.min(Math.max(block.level, 1), 3)}` as "h1" | "h2" | "h3";
            return <Heading key={index}>{renderInlineMarkdown(block.text, highlightText)}</Heading>;
          }
          case "list":
            return (
              <ul key={index}>
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>{renderInlineMarkdown(item, highlightText)}</li>
                ))}
              </ul>
            );
          case "ordered-list":
            return (
              <ol key={index}>
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>{renderInlineMarkdown(item, highlightText)}</li>
                ))}
              </ol>
            );
          case "quote":
            return <blockquote key={index}>{block.items.map((item, itemIndex) => <p key={itemIndex}>{renderInlineMarkdown(item, highlightText)}</p>)}</blockquote>;
          case "code":
            return (
              <pre key={index}>
                <code>{block.text}</code>
              </pre>
            );
          case "paragraph":
            return <p key={index}>{renderInlineMarkdown(block.text, highlightText)}</p>;
          default:
            return null;
        }
      })}
    </>
  );
}

export function parseMarkdownBlocks(content: string): MarkdownBlock[] {
  const lines = content.replace(/\r\n?/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let paragraph: string[] = [];
  let list: { type: "list" | "ordered-list" | "quote"; items: string[] } | null = null;
  let code: string[] | null = null;

  const flushParagraph = () => {
    if (paragraph.length > 0) {
      blocks.push({ type: "paragraph", text: paragraph.join(" ").trim() });
      paragraph = [];
    }
  };
  const flushList = () => {
    if (list && list.items.length > 0) {
      blocks.push(list);
    }
    list = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    if (line.trim().startsWith("```")) {
      flushParagraph();
      flushList();
      if (code) {
        blocks.push({ type: "code", text: code.join("\n") });
        code = null;
      } else {
        code = [];
      }
      continue;
    }
    if (code) {
      code.push(rawLine);
      continue;
    }
    if (!line.trim()) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push({ type: "heading", level: heading[1].length, text: heading[2].trim() });
      continue;
    }
    const quote = /^>\s?(.*)$/.exec(line);
    if (quote) {
      flushParagraph();
      if (!list || list.type !== "quote") {
        flushList();
        list = { type: "quote", items: [] };
      }
      list.items.push(quote[1].trim());
      continue;
    }
    const unordered = /^[-*]\s+(.+)$/.exec(line);
    if (unordered) {
      flushParagraph();
      if (!list || list.type !== "list") {
        flushList();
        list = { type: "list", items: [] };
      }
      list.items.push(unordered[1].trim());
      continue;
    }
    const ordered = /^\d+[.)]\s+(.+)$/.exec(line);
    if (ordered) {
      flushParagraph();
      if (!list || list.type !== "ordered-list") {
        flushList();
        list = { type: "ordered-list", items: [] };
      }
      list.items.push(ordered[1].trim());
      continue;
    }
    flushList();
    paragraph.push(line.trim());
  }
  if (code) {
    blocks.push({ type: "code", text: code.join("\n") });
  }
  flushParagraph();
  flushList();
  return blocks.filter((block) => {
    switch (block.type) {
      case "list":
      case "ordered-list":
      case "quote":
        return block.items.some((item) => item.trim());
      case "heading":
      case "paragraph":
      case "code":
        return Boolean(block.text.trim());
      default:
        return false;
    }
  });
}

export function renderInlineMarkdown(text: string, highlight = "") {
  const parts: React.ReactNode[] = [];
  const pattern = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(text))) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${match.index}-${token}`;
    if (token.startsWith("`")) {
      parts.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith("**")) {
      parts.push(<strong key={key}>{highlightInlineText(token.slice(2, -2), highlight, key)}</strong>);
    } else if (token.startsWith("*")) {
      parts.push(<em key={key}>{highlightInlineText(token.slice(1, -1), highlight, key)}</em>);
    } else {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token);
      parts.push(link ? <a key={key} href={link[2]} target="_blank" rel="noreferrer">{highlightInlineText(link[1], highlight, key)}</a> : highlightInlineText(token, highlight, key));
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push(highlightInlineText(text.slice(lastIndex), highlight, `tail-${lastIndex}`));
  }
  return parts;
}

export function highlightInlineText(text: string, query: string, keyPrefix: string): React.ReactNode {
  const needle = query.trim();
  if (!needle) {
    return text;
  }
  const lowered = text.toLocaleLowerCase();
  const lowerNeedle = needle.toLocaleLowerCase();
  const nodes: React.ReactNode[] = [];
  let cursor = 0;
  let index = lowered.indexOf(lowerNeedle, cursor);
  while (index >= 0) {
    if (index > cursor) {
      nodes.push(text.slice(cursor, index));
    }
    nodes.push(<mark key={`${keyPrefix}-${index}`}>{text.slice(index, index + needle.length)}</mark>);
    cursor = index + needle.length;
    index = lowered.indexOf(lowerNeedle, cursor);
  }
  if (cursor < text.length) {
    nodes.push(text.slice(cursor));
  }
  return nodes.length ? nodes : text;
}
