import { describe, expect, it } from "vitest";
import { parseInline, parseMarkdown, sanitizeHref } from "./markdown";

describe("sanitizeHref 协议白名单", () => {
  it("放行 http/https/mailto", () => {
    expect(sanitizeHref("https://example.com/a?b=1")).toBe("https://example.com/a?b=1");
    expect(sanitizeHref("http://example.com")).toBe("http://example.com");
    expect(sanitizeHref("mailto:a@b.com")).toBe("mailto:a@b.com");
  });

  it("拦截 javascript/data/相对协议", () => {
    expect(sanitizeHref("javascript:alert(1)")).toBe("");
    expect(sanitizeHref("data:text/html,<script>alert(1)</script>")).toBe("");
    expect(sanitizeHref("//evil.com")).toBe("");
    expect(sanitizeHref("vbscript:x")).toBe("");
  });
});

describe("parseInline 行内语法", () => {
  it("解析加粗 / 行内代码 / 链接", () => {
    const tokens = parseInline("**注意** `order_1` 详见[帮助](https://help.example.com)");
    expect(tokens).toEqual([
      { kind: "bold", text: "注意" },
      { kind: "text", text: " " },
      { kind: "code", text: "order_1" },
      { kind: "text", text: " 详见" },
      { kind: "link", text: "帮助", href: "https://help.example.com" },
    ]);
  });

  it("非法协议链接按原文文本渲染（不产生 link token）", () => {
    const tokens = parseInline("[点我](javascript:alert(1))");
    expect(tokens.every((t) => t.kind === "text")).toBe(true);
  });

  it("XSS 源码保持纯文本 token（React 渲染层转义）", () => {
    const tokens = parseInline('<img src=x onerror="alert(1)"> **正常**');
    expect(tokens[0]).toEqual({ kind: "text", text: '<img src=x onerror="alert(1)"> ' });
  });
});

describe("parseMarkdown 块级语法", () => {
  it("段落 + 软换行", () => {
    const blocks = parseMarkdown("第一行\n第二行");
    expect(blocks).toHaveLength(1);
    const text = (blocks[0] as any).inline.map((t: any) => t.text ?? "").join("");
    expect(text).toContain("第一行\n第二行");
  });

  it("无序列表与有序列表分组", () => {
    const blocks = parseMarkdown("- 甲\n- 乙\n\n1. 一\n2. 二");
    expect(blocks.map((b) => b.kind)).toEqual(["list", "list"]);
    expect((blocks[0] as any).ordered).toBe(false);
    expect((blocks[1] as any).ordered).toBe(true);
    expect((blocks[0] as any).items).toHaveLength(2);
  });

  it("列表项内联语法生效", () => {
    const blocks = parseMarkdown("- 订单 **A123** 已支付");
    const item = (blocks[0] as any).items[0];
    expect(item.map((t: any) => t.kind)).toEqual(["text", "bold", "text"]);
  });

  it("空行分段，空文本返回空数组", () => {
    expect(parseMarkdown("")).toEqual([]);
    expect(parseMarkdown("a\n\nb")).toHaveLength(2);
  });
});
