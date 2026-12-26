import { useState } from "react";
import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Feedback, Field, Input, Json, LoadingError, Page, RecordTable, time, useAction, useResource,  type Data } from "@salebot/ui";
export function KnowledgePage() {
  const documents = useResource<Data[]>("/admin/knowledge/documents");
  const health = useResource<Data>("/admin/knowledge/health");
  const action = useAction();
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState("5");
  const [results, setResults] = useState<unknown>(null);
  const [file, setFile] = useState<File | null>(null);
  const graph = useResource<Data>("/admin/knowledge/graph/stats");
  const [imageQuery, setImageQuery] = useState("");
  const [graphResult, setGraphResult] = useState<unknown>(null);
  async function buildGraph() {
    const result = await action.run(() => api.post("/admin/knowledge/graph/build", {}), "已提交图谱构建任务");
    if (result) { setGraphResult(result); await graph.reload(); }
  }
  async function searchImages() {
    const result = await action.run(() => api.post("/admin/knowledge/images/search", { query: imageQuery, top_k: 5 }), "图片检索完成");
    if (result !== undefined) setGraphResult(result);
  }
  async function remove(id: string) { if (!window.confirm(`确定删除知识文档 ${id}？`)) return; const result = await action.run(() => api.delete(`/admin/knowledge/documents/${encodeURIComponent(id)}`), "文档已删除"); if (result) await documents.reload(); }
  async function search() { const result = await action.run(() => api.post("/admin/knowledge/search", { query, top_k: Number(topK) || 5 }), "检索完成"); if (result !== undefined) setResults(result); }
  async function uploadFile() {
    if (!file) return;
    const result = await action.run(() => api.upload("/admin/knowledge/files", file), "文件已提交外部知识库摄入");
    if (result) { setFile(null); await documents.reload(); await health.reload(); }
  }
  return <Page title="知识库" description="通过外部 RAG 服务管理文档、检查索引健康并执行检索">
    <div className="two-columns"><ActionForm title="上传文本文档" fields={[{ name: "title", label: "文档标题", required: true }, { name: "content", label: "文档正文", type: "textarea", required: true }]} onSubmit={(values) => api.post("/admin/knowledge/documents", values)} onSuccess={() => documents.reload()} /><Card title="知识库健康状态" actions={<Button variant="secondary" onClick={() => void health.reload()}>检查</Button>}><LoadingError loading={health.loading} error={health.error} />{!health.loading && !health.error && <Json value={health.data} />}</Card></div>
    <Card title="上传知识文件"><div className="filters"><Field label="选择文件（由外部知识库解析与索引）"><Input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field><Button disabled={action.busy || !file} onClick={() => void uploadFile()}>上传并摄入</Button></div></Card>
    <Card title="知识图谱与图片检索" actions={<Button variant="secondary" onClick={() => void graph.reload()}>刷新</Button>}>
      <div className="filters"><Button disabled={action.busy} onClick={() => void buildGraph()}>触发图谱构建</Button><Field label="以文搜图"><Input value={imageQuery} onChange={(e) => setImageQuery(e.target.value)} placeholder="图片描述" /></Field><Button disabled={action.busy || !imageQuery.trim()} onClick={() => void searchImages()}>搜图</Button></div>
      <LoadingError loading={graph.loading} error={graph.error} />{graph.data && <Json value={graph.data} />}{graphResult !== null && <Json value={graphResult} />}
    </Card>
    <Feedback error={action.error} message={action.message} /><Card title="知识检索"><div className="filters"><Field label="查询内容"><Input value={query} onChange={(e) => setQuery(e.target.value)} /></Field><Field label="返回数量"><Input type="number" min="1" max="20" value={topK} onChange={(e) => setTopK(e.target.value)} /></Field><Button disabled={action.busy || !query.trim()} onClick={() => void search()}>搜索</Button></div>{results !== null && <Json value={results} />}</Card>
    <Card title="文档列表" actions={<Button variant="secondary" onClick={() => void documents.reload()}>刷新</Button>}><LoadingError loading={documents.loading} error={documents.error} />{!documents.loading && !documents.error && <RecordTable items={asItems(documents.data)} columns={[{ key: "doc_id", label: "文档 ID", render: (row) => row.doc_id || row.id }, { key: "title", label: "标题" }, { key: "content", label: "内容" }, { key: "created_at", label: "创建时间", render: (row) => time(row.created_at) }]} onOpen={(row) => void remove(row.doc_id || row.id)} openLabel="删除" />}</Card>
  </Page>;
}

