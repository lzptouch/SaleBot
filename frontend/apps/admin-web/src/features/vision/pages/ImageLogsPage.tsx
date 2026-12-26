import { useState } from "react";
import { asItems, Button, Card, Json, LoadingError, Page, RecordTable, time, useResource,  type Data } from "@salebot/ui";
export function ImageLogsPage() {
  const [kind, setKind] = useState<"request" | "response">("request");
  const logs = useResource<Data[]>(`/admin/images/${kind}-logs?page=1&page_size=30`);
  const [detail, setDetail] = useState<Data | null>(null);
  return <Page title="图像审计日志" description="请求早期同步写、响应后置落盘（秒级延迟属设计使然）">
    <Card title={kind === "request" ? "请求日志" : "响应日志"} actions={<div className="filters"><Button variant={kind === "request" ? "primary" : "secondary"} onClick={() => { setKind("request"); setDetail(null); }}>请求</Button><Button variant={kind === "response" ? "primary" : "secondary"} onClick={() => { setKind("response"); setDetail(null); }}>响应</Button><Button variant="secondary" onClick={() => void logs.reload()}>刷新</Button></div>}>
      <LoadingError loading={logs.loading} error={logs.error} />
      <RecordTable items={asItems(logs.data)} columns={[
        { key: "id", label: "ID" },
        { key: "created_at", label: "时间", render: (r) => time(r.created_at) },
        ...(kind === "request"
          ? [{ key: "message_id", label: "消息标识" }, { key: "account_id", label: "账号" }, { key: "image_count", label: "图片数" }]
          : [{ key: "request_id", label: "请求ID" }, { key: "is_success", label: "成功", render: (r: Data) => String(r.is_success) }, { key: "latency_ms", label: "耗时(ms)" }]),
        { key: "transaction_type", label: "图片类型" },
      ]} onOpen={setDetail} />
    </Card>
    {detail && <Card title="日志详情"><Json value={detail} /></Card>}
  </Page>;
}

