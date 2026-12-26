import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button, Card, Field, Page, RecordTable, Status, time, useResource, type Data } from "@salebot/ui";
import type { ReactNode } from "react";

export type Selection = { domain: string; id: string };

export function ConversationList({ domainTitle, children }: { domainTitle: string; children?: (selection: Selection | null, clear: () => void) => ReactNode }) {
  const [searchParams] = useSearchParams();
  const domain = searchParams.get("domain") === "sales" ? "sales" : "service";
  const [selected, setSelected] = useState<Selection | null>(null);
  const resource = useResource<Data[]>(`/admin/conversations?domain=${domain}`);
  const items = (Array.isArray(resource.data) ? resource.data : (resource.data as any)?.items ?? []).filter((row: Data) => row.domain === domain);
  return (
    <Page title={`${domainTitle}管理`} description={`查看${domainTitle}会话，支持管理员代发与业务操作`} actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}>
      <Card title={`会话列表（${items.length}）`}>
        <RecordTable items={items} columns={[
          { key: "domain", label: "业务域", render: (row) => <Status value={row.domain} /> },
          { key: "id", label: "会话 / 线程", render: (row) => row.thread_id || row.id },
          { key: "account_id", label: "客户账号" },
          { key: "status", label: "状态", render: (row) => <Status value={row.status || row.stage} /> },
          { key: "assignee_id", label: "处理人" },
          { key: "updated_at", label: "最近活跃", render: (row) => time(row.last_active || row.updated_at) },
        ]} onOpen={(row) => setSelected({ domain, id: row.thread_id || row.id })} />
      </Card>
      {children?.(selected, () => setSelected(null))}
    </Page>
  );
}
