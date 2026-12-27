import type { ReactNode } from "react";

/** 富文本消息渲染（W6-2）：Markdown 子集的安全渲染。
 *
 * 安全模型：**永不使用 dangerouslySetInnerHTML**。解析阶段把源码切成纯数据 token，
 * 渲染阶段只产出白名单元素（strong/code/a/ul/ol/li/p/br），所有文本以 React
 * 文本节点注入（React 自动转义），链接 href 经协议白名单过滤。
 * 支持子集：段落、软换行、**加粗**、`行内代码`、- 无序列表、1. 有序列表、
 * [文字](http/https/mailto 链接)。
 */

export type InlineToken =
  | { kind: "text"; text: string }
  | { kind: "bold"; text: string }
  | { kind: "code"; text: string }
  | { kind: "link"; text: string; href: string };

export type BlockToken =
  | { kind: "paragraph"; inline: InlineToken[] }
  | { kind: "list"; ordered: boolean; items: InlineToken[][] };

const INLINE_RE = /(\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\([^)\n]+\))/g;

export function sanitizeHref(raw: string): string {
  const href = raw.trim();
  if (/^(https?:|mailto:)/i.test(href) && !href.startsWith("//")) return href;
  return "";
}

export function parseInline(text: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  let cursor = 0;
  for (const match of text.matchAll(INLINE_RE)) {
    const index = match.index ?? 0;
    if (index > cursor) tokens.push({ kind: "text", text: text.slice(cursor, index) });
    const raw = match[0];
    if (raw.startsWith("**") && raw.endsWith("**")) {
      tokens.push({ kind: "bold", text: raw.slice(2, -2) });
    } else if (raw.startsWith("`") && raw.endsWith("`")) {
      tokens.push({ kind: "code", text: raw.slice(1, -1) });
    } else {
      const body = raw.slice(1, -1);
      const splitAt = body.indexOf("](");
      const label = body.slice(0, splitAt);
      const href = sanitizeHref(body.slice(splitAt + 2));
      if (href) tokens.push({ kind: "link", text: label, href });
      else tokens.push({ kind: "text", text: raw }); // 非法协议按原文文本渲染
    }
    cursor = index + raw.length;
  }
  if (cursor < text.length) tokens.push({ kind: "text", text: text.slice(cursor) });
  return tokens;
}

export function parseMarkdown(text: string): BlockToken[] {
  const blocks: BlockToken[] = [];
  let paragraph: string[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;

  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push({ kind: "paragraph", inline: parseInline(paragraph.join("\n")) });
      paragraph = [];
    }
  };
  const flushList = () => {
    if (list) {
      blocks.push({ kind: "list", ordered: list.ordered, items: list.items.map(parseInline) });
      list = null;
    }
  };

  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*]\s+(.*)$/);
    const ordered = line.match(/^\s*\d+[.、]\s+(.*)$/);
    if (bullet || ordered) {
      flushParagraph();
      const orderedList = Boolean(ordered);
      if (!list || list.ordered !== orderedList) flushList();
      list = list ?? { ordered: orderedList, items: [] };
      list.items.push((bullet ?? ordered)?.[1] ?? "");
    } else if (!line.trim()) {
      flushParagraph();
      flushList();
    } else {
      flushList();
      paragraph.push(line);
    }
  }
  flushParagraph();
  flushList();
  return blocks;
}

function Inline({ tokens }: { tokens: InlineToken[] }): ReactNode {
  return (
    <>
      {tokens.map((token, index) => {
        if (token.kind === "bold") return <strong key={index}>{token.text}</strong>;
        if (token.kind === "code") return <code key={index} className="md-code">{token.text}</code>;
        if (token.kind === "link") {
          return (
            <a key={index} className="md-link" href={token.href} target="_blank" rel="noopener noreferrer">
              {token.text}
            </a>
          );
        }
        return <span key={index}>{token.text}</span>;
      })}
    </>
  );
}

export function MarkdownText({ text, className }: { text: string; className?: string }) {
  const blocks = parseMarkdown(text);
  return (
    <div className={className}>
      {blocks.map((block, index) => {
        if (block.kind === "paragraph") {
          return (
            <p className="md-p" key={index}>
              {block.inline.map((token, i) =>
                token.kind === "text" && token.text.includes("\n") ? (
                  token.text.split("\n").map((part, j) => (
                    <span key={`${i}-${j}`}>
                      {j > 0 && <br />}
                      {part}
                    </span>
                  ))
                ) : (
                  <Inline key={i} tokens={[token]} />
                )
              )}
            </p>
          );
        }
        return block.ordered ? (
          <ol className="md-list" key={index}>
            {block.items.map((item, i) => (
              <li key={i}><Inline tokens={item} /></li>
            ))}
          </ol>
        ) : (
          <ul className="md-list" key={index}>
            {block.items.map((item, i) => (
              <li key={i}><Inline tokens={item} /></li>
            ))}
          </ul>
        );
      })}
    </div>
  );
}
