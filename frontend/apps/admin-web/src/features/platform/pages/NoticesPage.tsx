import { api } from "@salebot/api-client";
import { ActionForm, asItems, Button, Card, Feedback, LoadingError, Page, RecordTable, Status, time, useAction, useResource, type Data } from "@salebot/ui";
export function NoticesPage() {
  const resource = useResource<Data[]>("/admin/notices");
  const action = useAction();
  async function revoke(id: string) { const result = await action.run(() => api.post(`/admin/notices/${encodeURIComponent(id)}/revoke`, {}), "公告已撤回"); if (result) await resource.reload(); }
  return <Page title="系统公告" description="发布面向全站的公告并撤回失效内容">
    <ActionForm title="发布公告" fields={[{ name: "title", label: "公告标题", required: true }, { name: "content", label: "公告内容", type: "textarea", required: true }, { name: "level", label: "级别", type: "select", initial: "info", options: [{ value: "info", label: "通知" }, { value: "warning", label: "提醒" }, { value: "critical", label: "重要" }] }]} onSubmit={(values) => api.post("/admin/notices", values)} onSuccess={() => resource.reload()} />
    <Feedback error={action.error} message={action.message} /><Card title="公告列表" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={asItems(resource.data)} columns={[{ key: "title", label: "标题" }, { key: "content", label: "内容" }, { key: "level", label: "级别", render: (row) => <Status value={row.level} /> }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "published_at", label: "发布时间", render: (row) => time(row.published_at) }]} onOpen={(row) => row.status === "published" ? void revoke(row.id) : undefined} openLabel="撤回" />}</Card>
  </Page>;
}
