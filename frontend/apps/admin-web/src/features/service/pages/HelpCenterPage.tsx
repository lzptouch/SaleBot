import { useState } from "react";
import { api } from "@salebot/api-client";
import { Badge, Button, Card, Field, Input, Textarea, statusText } from "@salebot/ui";
import { ActionForm, asItems, Data, Feedback, LoadingError, Page, RecordTable, useAction, useResource } from "@salebot/ui";

export default function HelpCenterPage() {
  const articles = useResource<Data[]>("/admin/help/articles");
  const policy = useResource<Data>("/admin/sla/policy");
  const action = useAction();
  const [selected, setSelected] = useState<Data | null>(null);
  const [minutes, setMinutes] = useState("");
  const [hours, setHours] = useState("");

  async function savePolicy() {
    const first = Number(minutes || policy.data?.first_response_minutes || 5);
    const resolve = Number(hours || policy.data?.handoff_resolve_minutes || 60);
    const result = await action.run(() => api.put("/admin/sla/policy", { first_response_minutes: first, handoff_resolve_minutes: resolve }), "SLA 策略已保存");
    if (result) { setMinutes(""); setHours(""); await policy.reload(); }
  }

  return (
    <Page title="帮助中心与 SLA" description="维护用户自助帮助文章，配置转人工首响与解决时限并手动触发超时扫描">
      <Feedback error={action.error} message={action.message} />
      <div className="two-columns">
        <Card title="SLA 策略">
          <LoadingError loading={policy.loading} error={policy.error} />
          <div className="form-row">
            <Field label="首响时限（分钟）"><Input type="number" value={minutes} placeholder={String(policy.data?.first_response_minutes ?? 5)} onChange={(e) => setMinutes(e.target.value)} /></Field>
            <Field label="解决时限（分钟）"><Input type="number" value={hours} placeholder={String(policy.data?.handoff_resolve_minutes ?? 60)} onChange={(e) => setHours(e.target.value)} /></Field>
          </div>
          <div className="toolbar">
            <Button disabled={action.busy} onClick={() => void savePolicy()}>保存策略</Button>
            <Button variant="secondary" disabled={action.busy} onClick={() => void action.run(() => api.post("/admin/sla/scan", {}), "SLA 扫描完成")}>立即扫描超时</Button>
          </div>
        </Card>
        <ActionForm
          key={selected?.id ?? "new"}
          title={selected ? `编辑文章 · ${selected.id}` : "新建帮助文章"}
          submitLabel={selected ? "保存修改" : "发布文章"}
          fields={[
            { name: "title", label: "文章标题", required: true, initial: selected?.title ?? "" },
            { name: "category", label: "分类", initial: selected?.category ?? "通用" },
            { name: "summary", label: "摘要", initial: selected?.summary ?? "" },
            { name: "content", label: "正文", type: "textarea", required: true, initial: selected?.content ?? "" },
          ]}
          onSubmit={(values) => selected ? api.patch(`/admin/help/articles/${encodeURIComponent(selected.id)}`, values) : api.post("/admin/help/articles", values)}
          onSuccess={async () => { setSelected(null); await articles.reload(); }}
        />
      </div>
      <Card title="帮助文章列表" actions={<Button variant="secondary" onClick={() => { setSelected(null); void articles.reload(); }}>刷新</Button>}>
        <LoadingError loading={articles.loading} error={articles.error} />
        <RecordTable
          items={asItems(articles.data)}
          columns={[
            { key: "title", label: "标题" },
            { key: "category", label: "分类" },
            { key: "status", label: "状态", render: (row) => <Badge tone={row.status === "published" ? "green" : "default"}>{statusText(row.status)}</Badge> },
            { key: "view_count", label: "阅读" },
            { key: "helpful_count", label: "有帮助" },
          ]}
          onOpen={setSelected}
          openLabel="编辑"
        />
        {selected && <Button variant="danger" disabled={action.busy} onClick={() => void action.run(() => api.delete(`/admin/help/articles/${encodeURIComponent(selected.id)}`), "文章已删除").then((r) => { if (r) { setSelected(null); void articles.reload(); } })}>删除选中文章</Button>}
      </Card>
    </Page>
  );
}
