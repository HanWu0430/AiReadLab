import katex from "katex";
import { useMemo } from "react";
import type React from "react";
import type { MarkdownBlock, MarkdownTableAlignment } from "../ui-types";

const HORIZONTAL_RULE_RE = /^(?:(-)(?:\s*-){2,}|(\*)(?:\s*\*){2,}|(_)(?:\s*_){2,})$/;

/**
 * Renders an inline citation marker such as `[1]`, `[1, 3]`, `[^2]` or `【4】`.
 * Return `null` to leave the original text untouched (e.g. unknown index).
 */
export type CitationRenderer = (indices: number[], key: string) => React.ReactNode | null;

const CITATION_MARKER_RE = /^(?:\[\^?(\d{1,3}(?:\s*[,，、]\s*\d{1,3})*)\](?!\()|【(\d{1,3}(?:\s*[,，、]\s*\d{1,3})*)】)/;

export function MarkdownContent({
  content,
  highlight = "",
  renderCitation
}: {
  content: string;
  highlight?: string;
  renderCitation?: CitationRenderer;
}) {
  const blocks = useMemo(() => parseMarkdownBlocks(content), [content]);
  const highlightText = highlight.trim();
  const renderInline = (text: string) => renderInlineMarkdown(text, highlightText, renderCitation);
  if (blocks.length === 0) {
    return <span>暂无内容。</span>;
  }
  return (
    <>
      {blocks.map((block, index) => {
        switch (block.type) {
          case "heading": {
            const Heading = `h${Math.min(Math.max(block.level, 1), 3)}` as "h1" | "h2" | "h3";
            return <Heading key={index}>{renderInline(block.text)}</Heading>;
          }
          case "list":
            return (
              <ul key={index}>
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>{renderInline(item)}</li>
                ))}
              </ul>
            );
          case "ordered-list":
            return (
              <ol key={index}>
                {block.items.map((item, itemIndex) => (
                  <li key={itemIndex}>{renderInline(item)}</li>
                ))}
              </ol>
            );
          case "quote":
            return (
              <blockquote key={index}>
                {block.items.map((item, itemIndex) => (
                  <p key={itemIndex}>{renderInline(item)}</p>
                ))}
              </blockquote>
            );
          case "code":
            return (
              <pre key={index}>
                <code>{block.text}</code>
              </pre>
            );
          case "math":
            return renderMathNode(block.text, true, `math-block-${index}`, highlightText);
          case "table":
            return (
              <div key={index} className="markdown-table-wrap">
                <table>
                  <thead>
                    <tr>
                      {block.headers.map((header, cellIndex) => {
                        const align = block.alignments[cellIndex];
                        return (
                          <th key={cellIndex} style={align ? { textAlign: align } : undefined}>
                            {header ? renderInline(header) : null}
                          </th>
                        );
                      })}
                    </tr>
                  </thead>
                  {block.rows.length > 0 && (
                    <tbody>
                      {block.rows.map((row, rowIndex) => (
                        <tr key={rowIndex}>
                          {block.headers.map((_, cellIndex) => {
                            const align = block.alignments[cellIndex];
                            const cell = row[cellIndex] ?? "";
                            return (
                              <td key={cellIndex} style={align ? { textAlign: align } : undefined}>
                                {cell ? renderInline(cell) : null}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  )}
                </table>
              </div>
            );
          case "hr":
            return <hr key={index} />;
          case "paragraph":
            return <p key={index}>{renderInline(block.text)}</p>;
          default:
            return null;
        }
      })}
    </>
  );
}

function renderMathHtml(tex: string, displayMode: boolean): string | null {
  const trimmed = tex.trim();
  if (!trimmed) {
    return null;
  }
  try {
    return katex.renderToString(trimmed, {
      displayMode,
      throwOnError: false,
      strict: "ignore",
      trust: false
    });
  } catch {
    return null;
  }
}

function renderMathNode(
  tex: string,
  displayMode: boolean,
  key: string,
  highlight = "",
  asInlineElement = false
): React.ReactNode {
  const trimmed = tex.trim();
  const html = renderMathHtml(trimmed, displayMode);
  const needle = highlight.trim();
  const isHighlighted = Boolean(needle && trimmed.toLocaleLowerCase().includes(needle.toLocaleLowerCase()));
  const className = [
    displayMode ? "markdown-math-block" : "markdown-math-inline",
    isHighlighted ? "markdown-math-highlight" : ""
  ]
    .filter(Boolean)
    .join(" ");

  if (!html) {
    return displayMode && !asInlineElement ? (
      <pre key={key} className={className}>
        <code>{highlightInlineText(trimmed, highlight, key)}</code>
      </pre>
    ) : (
      <code key={key} className={className}>
        {highlightInlineText(trimmed, highlight, key)}
      </code>
    );
  }

  return displayMode && !asInlineElement ? (
    <div key={key} className={className} dangerouslySetInnerHTML={{ __html: html }} />
  ) : (
    <span key={key} className={className} dangerouslySetInnerHTML={{ __html: html }} />
  );
}

function isEscapedAt(text: string, index: number): boolean {
  let backslashes = 0;
  for (let i = index - 1; i >= 0 && text[i] === "\\"; i -= 1) {
    backslashes += 1;
  }
  return backslashes % 2 === 1;
}

function findInlineMathClose(text: string, openIndex: number): number {
  if (text[openIndex] !== "$" || text[openIndex + 1] === "$" || isEscapedAt(text, openIndex)) {
    return -1;
  }
  if (/\s/.test(text[openIndex + 1] ?? " ")) {
    return -1;
  }
  for (let j = openIndex + 1; j < text.length; j += 1) {
    const ch = text[j];
    if (ch === "\n" || ch === "`") {
      return -1;
    }
    if (ch === "\\" && j + 1 < text.length) {
      j += 1;
      continue;
    }
    if (ch === "$") {
      if (text[j + 1] !== "$" && !/\d/.test(text[j + 1] ?? "")) {
        return j;
      }
      return -1;
    }
  }
  return -1;
}

function matchDisplayMathLine(
  trimmed: string
): { kind: "single"; text: string } | { kind: "open"; delimiter: "$$" | "\\["; firstLine: string | null } | null {
  const singleLineDollarMath = /^\$\$([\s\S]+?)\$\$$/.exec(trimmed);
  if (singleLineDollarMath && !singleLineDollarMath[1].includes("$$")) {
    const expr = singleLineDollarMath[1].trim();
    return expr ? { kind: "single", text: expr } : null;
  }

  const singleLineBracketMath = /^\\\[([\s\S]+?)\\\]$/.exec(trimmed);
  if (singleLineBracketMath) {
    const expr = singleLineBracketMath[1].trim();
    return expr ? { kind: "single", text: expr } : null;
  }

  if (trimmed === "$$" || trimmed.startsWith("$$")) {
    const rest = trimmed.slice(2).trim();
    if (!rest.includes("$$")) {
      return { kind: "open", delimiter: "$$", firstLine: rest || null };
    }
  }

  if (trimmed === "\\[" || trimmed.startsWith("\\[")) {
    const rest = trimmed.slice(2).trim();
    if (!rest.includes("\\]")) {
      return { kind: "open", delimiter: "\\[", firstLine: rest || null };
    }
  }

  return null;
}

function splitTableRowCells(rawLine: string): { cells: string[]; hasPipe: boolean } {
  const trimmed = rawLine.trim();
  if (!trimmed.includes("|")) {
    return { cells: [trimmed], hasPipe: false };
  }

  const hasLeadingPipe = trimmed.startsWith("|");
  const hasTrailingPipe =
    trimmed.length > (hasLeadingPipe ? 1 : 0) &&
    trimmed.endsWith("|") &&
    !isEscapedAt(trimmed, trimmed.length - 1);
  const start = hasLeadingPipe ? 1 : 0;
  const end = hasTrailingPipe ? trimmed.length - 1 : trimmed.length;
  const inner = trimmed.slice(start, end);

  const cells: string[] = [];
  let current = "";
  let foundUnquotedPipe = hasLeadingPipe || hasTrailingPipe;
  let i = 0;

  while (i < inner.length) {
    const ch = inner[i];

    // Preserve escaped sequences; keep \| intact inside math spans while unescaping \| outside math/code.
    if (ch === "\\" && i + 1 < inner.length) {
      if (inner[i + 1] === "|") {
        current += "|";
        i += 2;
        continue;
      }
      if (inner[i + 1] === "(") {
        const close = inner.indexOf("\\)", i + 2);
        if (close > i + 2) {
          current += inner.slice(i, close + 2);
          i = close + 2;
          continue;
        }
      }
      current += inner.slice(i, i + 2);
      i += 2;
      continue;
    }

    if (ch === "`") {
      let tickLen = 0;
      while (inner[i + tickLen] === "`") {
        tickLen += 1;
      }
      let j = i + tickLen;
      let close = -1;
      while (j < inner.length) {
        if (inner[j] === "`") {
          let run = 0;
          while (inner[j + run] === "`") {
            run += 1;
          }
          if (run === tickLen) {
            close = j;
            break;
          }
          j += run;
          continue;
        }
        j += 1;
      }
      if (close !== -1) {
        current += inner.slice(i, close + tickLen);
        i = close + tickLen;
        continue;
      }
      current += inner.slice(i, i + tickLen);
      i += tickLen;
      continue;
    }

    if (ch === "$") {
      if (inner[i + 1] === "$") {
        const close = inner.indexOf("$$", i + 2);
        if (close > i + 2) {
          current += inner.slice(i, close + 2);
          i = close + 2;
          continue;
        }
      } else {
        const close = findInlineMathClose(inner, i);
        if (close > i + 1 && isLikelyInlineMath(inner.slice(i + 1, close))) {
          current += inner.slice(i, close + 1);
          i = close + 1;
          continue;
        }
      }
    }

    if (ch === "|") {
      foundUnquotedPipe = true;
      cells.push(current.trim());
      current = "";
      i += 1;
      continue;
    }

    current += ch;
    i += 1;
  }

  cells.push(current.trim());
  return { cells, hasPipe: foundUnquotedPipe };
}

function isTableInterruptingLine(line: string, trimmed: string): boolean {
  if (!trimmed || trimmed.startsWith("```") || matchDisplayMathLine(trimmed)) {
    return true;
  }
  if (/^(#{1,6})\s+(.+)$/.test(line) || HORIZONTAL_RULE_RE.test(trimmed)) {
    return true;
  }
  return /^>\s?(.*)$/.test(line) || /^[-*]\s+(.+)$/.test(line) || /^\d+[.)]\s+(.+)$/.test(line);
}

function parseTableHeaderRow(line: string, trimmed: string): string[] | null {
  if (!trimmed || !trimmed.includes("|") || isTableInterruptingLine(line, trimmed)) {
    return null;
  }
  const { cells, hasPipe } = splitTableRowCells(trimmed);
  if (!hasPipe || cells.length === 0) {
    return null;
  }
  if (cells.length === 1 && !cells[0]) {
    return null;
  }
  return cells;
}

function parseTableDelimiterRow(rawLine: string): MarkdownTableAlignment[] | null {
  const trimmed = rawLine.trim();
  if (!trimmed || !trimmed.includes("|")) {
    return null;
  }
  const { cells, hasPipe } = splitTableRowCells(trimmed);
  if (!hasPipe || cells.length === 0) {
    return null;
  }
  const alignments: MarkdownTableAlignment[] = [];
  for (const cell of cells) {
    if (!/^:?-{1,}:?$/.test(cell)) {
      return null;
    }
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    alignments.push(left && right ? "center" : left ? "left" : right ? "right" : null);
  }
  return alignments;
}

function parseTableBodyRow(rawLine: string, colCount: number): string[] | null {
  const trimmed = rawLine.trim();
  if (!trimmed.includes("|")) {
    return null;
  }
  const { cells, hasPipe } = splitTableRowCells(trimmed);
  if (!hasPipe) {
    return null;
  }
  const normalized = cells.slice(0, colCount);
  while (normalized.length < colCount) {
    normalized.push("");
  }
  return normalized;
}

export function parseMarkdownBlocks(content: string): MarkdownBlock[] {
  const lines = content.replace(/\r\n?/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let paragraph: string[] = [];
  let list: { type: "list" | "ordered-list" | "quote"; items: string[] } | null = null;
  let code: string[] | null = null;
  let math: { delimiter: "$$" | "\\["; lines: string[] } | null = null;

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
  const flushMath = () => {
    if (math) {
      const text = math.lines.join("\n").trim();
      if (text) {
        blocks.push({ type: "math", text });
      }
      math = null;
    }
  };

  for (let i = 0; i < lines.length; i += 1) {
    const rawLine = lines[i];
    const line = rawLine.trimEnd();
    const trimmed = line.trim();

    if (trimmed.startsWith("```")) {
      flushParagraph();
      flushList();
      flushMath();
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

    if (math) {
      const closing = math.delimiter === "$$" ? "$$" : "\\]";
      if (trimmed === closing) {
        flushMath();
        continue;
      }
      if (trimmed.endsWith(closing)) {
        const beforeClose = trimmed.slice(0, -closing.length).trimEnd();
        if (beforeClose) {
          math.lines.push(beforeClose);
        }
        flushMath();
        continue;
      }
      math.lines.push(rawLine);
      continue;
    }

    const displayMath = matchDisplayMathLine(trimmed);
    if (displayMath) {
      flushParagraph();
      flushList();
      if (displayMath.kind === "single") {
        blocks.push({ type: "math", text: displayMath.text });
      } else {
        math = {
          delimiter: displayMath.delimiter,
          lines: displayMath.firstLine ? [displayMath.firstLine] : []
        };
      }
      continue;
    }

    if (!trimmed) {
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
    if (HORIZONTAL_RULE_RE.test(trimmed)) {
      flushParagraph();
      flushList();
      blocks.push({ type: "hr" });
      continue;
    }
    if (i + 1 < lines.length) {
      const headers = parseTableHeaderRow(line, trimmed);
      const alignments = headers ? parseTableDelimiterRow(lines[i + 1]) : null;
      if (headers && alignments && headers.length === alignments.length) {
        flushParagraph();
        flushList();
        const rows: string[][] = [];
        let rowIndex = i + 2;
        while (rowIndex < lines.length) {
          const rowLine = lines[rowIndex].trimEnd();
          const rowTrimmed = rowLine.trim();
          if (isTableInterruptingLine(rowLine, rowTrimmed)) {
            break;
          }
          const parsedRow = parseTableBodyRow(rowLine, headers.length);
          if (!parsedRow) {
            break;
          }
          rows.push(parsedRow);
          rowIndex += 1;
        }
        blocks.push({ type: "table", headers, alignments, rows });
        i = rowIndex - 1;
        continue;
      }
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
    paragraph.push(trimmed);
  }
  if (code) {
    blocks.push({ type: "code", text: code.join("\n") });
  }
  flushMath();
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
      case "math":
        return Boolean(block.text.trim());
      case "table":
        return block.headers.length > 0;
      case "hr":
        return true;
      default:
        return false;
    }
  });
}

function isLikelyInlineMath(expr: string): boolean {
  if (!expr || /^\s|\s$/.test(expr)) {
    return false;
  }
  // Protect currency amounts like "$100，变量$x$" when a bare number runs into CJK prose without LaTeX commands.
  if (/^\d/.test(expr) && /[\u4e00-\u9fff]/.test(expr) && !expr.includes("\\")) {
    return false;
  }
  return true;
}

export function renderInlineMarkdown(
  text: string,
  highlight = "",
  renderCitation?: CitationRenderer
): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  let plainStart = 0;
  let i = 0;

  const flushPlain = (end: number) => {
    if (end > plainStart) {
      parts.push(highlightInlineText(text.slice(plainStart, end), highlight, `text-${plainStart}`));
    }
  };

  while (i < text.length) {
    // 1. Inline code: `...` (highest precedence so $ inside code is never treated as math)
    if (text[i] === "`") {
      const close = text.indexOf("`", i + 1);
      if (close > i + 1) {
        flushPlain(i);
        const codeText = text.slice(i + 1, close);
        parts.push(<code key={`${i}-code`}>{codeText}</code>);
        i = close + 1;
        plainStart = i;
        continue;
      }
    }

    // 2. Display math inline: $$...$$
    if (text[i] === "$" && text[i + 1] === "$" && !isEscapedAt(text, i)) {
      const close = text.indexOf("$$", i + 2);
      if (close > i + 2) {
        const expr = text.slice(i + 2, close).trim();
        if (expr) {
          flushPlain(i);
          parts.push(renderMathNode(expr, true, `${i}-dmath`, highlight, true));
          i = close + 2;
          plainStart = i;
          continue;
        }
      }
    }

    // 3. Display math inline: \[...\]
    if (text[i] === "\\" && text[i + 1] === "[") {
      const close = text.indexOf("\\]", i + 2);
      if (close > i + 2) {
        const expr = text.slice(i + 2, close).trim();
        if (expr) {
          flushPlain(i);
          parts.push(renderMathNode(expr, true, `${i}-bmath`, highlight, true));
          i = close + 2;
          plainStart = i;
          continue;
        }
      }
    }

    // 4. Inline math: \(...\)
    if (text[i] === "\\" && text[i + 1] === "(") {
      const close = text.indexOf("\\)", i + 2);
      if (close > i + 2) {
        const expr = text.slice(i + 2, close).trim();
        if (expr) {
          flushPlain(i);
          parts.push(renderMathNode(expr, false, `${i}-pmath`, highlight, true));
          i = close + 2;
          plainStart = i;
          continue;
        }
      }
    }

    // 5. Inline math: $...$ (single line, no leading/trailing space, not followed by digit, never crossing `)
    if (text[i] === "$") {
      const close = findInlineMathClose(text, i);
      if (close > i + 1) {
        const expr = text.slice(i + 1, close);
        if (isLikelyInlineMath(expr)) {
          flushPlain(i);
          parts.push(renderMathNode(expr, false, `${i}-imath`, highlight, true));
          i = close + 1;
          plainStart = i;
          continue;
        }
      }
    }

    // 6. Bold: **...**
    if (text[i] === "*" && text[i + 1] === "*") {
      const close = text.indexOf("**", i + 2);
      if (close > i + 2) {
        flushPlain(i);
        parts.push(<strong key={`${i}-bold`}>{renderInlineMarkdown(text.slice(i + 2, close), highlight, renderCitation)}</strong>);
        i = close + 2;
        plainStart = i;
        continue;
      }
    }

    // 7. Italic: *...*
    if (text[i] === "*" && text[i + 1] !== "*") {
      const close = text.indexOf("*", i + 1);
      if (close > i + 1) {
        flushPlain(i);
        parts.push(<em key={`${i}-em`}>{renderInlineMarkdown(text.slice(i + 1, close), highlight, renderCitation)}</em>);
        i = close + 1;
        plainStart = i;
        continue;
      }
    }

    // 8. Citation markers: [1] / [1, 2] / [^3] / 【4】 (only when a renderer is supplied)
    if (renderCitation && (text[i] === "[" || text[i] === "【")) {
      const citeMatch = CITATION_MARKER_RE.exec(text.slice(i));
      if (citeMatch) {
        const indices = (citeMatch[1] ?? citeMatch[2] ?? "")
          .split(/[,，、]/)
          .map((part) => Number.parseInt(part.trim(), 10))
          .filter((value) => Number.isFinite(value));
        const node = indices.length ? renderCitation(indices, `${i}-cite`) : null;
        if (node) {
          flushPlain(i);
          parts.push(node);
          i += citeMatch[0].length;
          plainStart = i;
          continue;
        }
      }
    }

    // 9. Markdown link: [label](url)
    if (text[i] === "[") {
      const linkMatch = /^\[([^\]]+)\]\(([^)]+)\)/.exec(text.slice(i));
      if (linkMatch) {
        flushPlain(i);
        parts.push(
          <a key={`${i}-link`} href={linkMatch[2]} target="_blank" rel="noreferrer">
            {highlightInlineText(linkMatch[1], highlight, `${i}-link`)}
          </a>
        );
        i += linkMatch[0].length;
        plainStart = i;
        continue;
      }
    }

    // 10. Line break tag: <br>, <br/>, <br /> (commonly emitted inside Markdown table cells)
    if (text[i] === "<") {
      const brMatch = /^<br\s*\/?>/i.exec(text.slice(i));
      if (brMatch) {
        flushPlain(i);
        parts.push(<br key={`${i}-br`} />);
        i += brMatch[0].length;
        plainStart = i;
        continue;
      }
    }

    i += 1;
  }

  flushPlain(text.length);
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
