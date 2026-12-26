import { useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Button, Card, Feedback, Field, Input, Json, LoadingError, Page, RecordTable, Textarea, useAction, useResource,  type Data } from "@salebot/ui";
export function ToolsPage() {
  const resource = useResource<Data[] | string[]>("/admin/tools");
  const action = useAction();
  const [selected, setSelected] = useState("");
  const [expression, setExpression] = useState("1 + 2 * 3");
  const [content, setContent] = useState("SaleBot 文本统计");
  const [query, setQuery] = useState("");
  const [extra, setExtra] = useState("{}");
  const [result, setResult] = useState<unknown>(null);
  const tools = Array.from(new Map(asItems<Data | string>(resource.data).map((tool) => {
    const rawName = typeof tool === "string" ? tool : tool.name || tool.tool_name;
    const name = rawName === "search_products" ? "product_search" : rawName;
    return [name, { ...(typeof tool === "string" ? {} : tool), name, description: typeof tool === "string" ? "已注册工具" : tool.description }];
  })).values());
  if (tools.length && !tools.some((tool) => tool.name === "product_search")) tools.push({ name: "product_search", description: "商品搜索（q）" });
  async function invoke() {
    let args: Data = {};
    if (selected === "calculator") args = { expression };
    else if (selected === "text_stats") args = { text: content };
    else if (selected === "product_search") args = { q: query };
    else { try { args = JSON.parse(extra); } catch { action.setError("扩展参数必须是有效 JSON 对象"); return; } }
    const response = await action.run(() => api.post(`/admin/tools/${encodeURIComponent(selected)}/invoke`, { arguments: args }), `工具 ${selected} 调用完成`);
    if (response !== undefined) setResult(response);
  }
  return <Page title="工具调试" description="调用 calculator、text_stats、product_search 及其他已注册工具">
    <div className="two-columns"><Card title="可用工具" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={tools} columns={[{ key: "name", label: "工具名称" }, { key: "description", label: "说明" }]} onOpen={(row) => { setSelected(row.name); setResult(null); }} openLabel="调用" />}</Card><Card title={selected ? `调用 ${selected}` : "选择工具"}>{selected ? <><Feedback error={action.error} message={action.message} />{selected === "calculator" && <Field label="数学表达式 expression"><Input value={expression} onChange={(e) => setExpression(e.target.value)} /></Field>}{selected === "text_stats" && <Field label="统计文本 text"><Textarea value={content} onChange={(e) => setContent(e.target.value)} /></Field>}{selected === "product_search" && <Field label="搜索关键词 q"><Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="商品名、SKU 或分类" /></Field>}{!["calculator", "text_stats", "product_search"].includes(selected) && <Field label="arguments JSON"><Textarea value={extra} onChange={(e) => setExtra(e.target.value)} /></Field>}<Button disabled={action.busy || (selected === "product_search" && !query.trim())} onClick={() => void invoke()}>执行工具</Button></> : <p className="muted">从左侧工具列表选择一个工具。</p>}</Card></div>{result !== null && <Card title="工具返回结果"><Json value={result} /></Card>}
  </Page>;
}

