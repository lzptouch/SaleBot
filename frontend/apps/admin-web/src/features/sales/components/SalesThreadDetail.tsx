import { asItems } from "@salebot/ui";
import type { Selection } from "../../../shared/ConversationList";
import { useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card, Field, Feedback, Input, Json, LoadingError, Messages, Textarea, useAction, useResource, type Data } from "@salebot/ui";
import type { Message } from "@salebot/types";

export function SalesActionBox({ accountId }: { accountId: string }) {
  const action = useAction();
  const [sku, setSku] = useState("SKU-PRO");
  const [qty, setQty] = useState("1");
  const [startAt, setStartAt] = useState("");
  const [followTitle, setFollowTitle] = useState("");
  async function submit(kind: "quote" | "followup" | "appointment") {
    const body = kind === "quote"
      ? { account_id: accountId, items: [{ sku, quantity: Number(qty) || 1 }] }
      : kind === "followup"
        ? { account_id: accountId, title: followTitle }
        : { account_id: accountId, start_at: startAt, title: "产品演示预约" };
    await action.run(() => api.post(`/admin/sales/${kind === "quote" ? "quotes" : kind === "followup" ? "followups" : "appointments"}`, body), "销售行动已创建");
  }
  return <div className="app-stack"><hr /><h3>销售行动</h3><Feedback error={action.error} message={action.message} />
    <div className="app-grid-3">
      <div><Field label="报价 SKU"><Input value={sku} onChange={(e) => setSku(e.target.value)} /></Field><Field label="数量"><Input type="number" value={qty} onChange={(e) => setQty(e.target.value)} /></Field><Button variant="secondary" disabled={action.busy || !accountId} onClick={() => void submit("quote")}>生成报价</Button></div>
      <div><Field label="预约时间"><Input type="datetime-local" value={startAt} onChange={(e) => setStartAt(e.target.value)} /></Field><Button variant="secondary" disabled={action.busy || !startAt} onClick={() => void submit("appointment")}>预约演示</Button></div>
      <div><Field label="跟进事项"><Input value={followTitle} onChange={(e) => setFollowTitle(e.target.value)} placeholder="例如：明日回访报价" /></Field><Button variant="secondary" disabled={action.busy || !followTitle.trim()} onClick={() => void submit("followup")}>创建跟进</Button></div>
    </div>
  </div>;
}

export function SalesThreadDetail({ selection }: { selection: Selection }) {
  const base = `/admin/sales/threads/${encodeURIComponent(selection.id)}`;
  const resource = useResource<Data>(base);
  const action = useAction();
  const [text, setText] = useState("");
  const [reason, setReason] = useState("管理员强制结束");
  const [targetId, setTargetId] = useState("");
  async function operate(suffix: string, body: Data, success: string) {
    const result = await action.run(() => api.post(`${base}/${suffix}`, body), success);
    if (result) { setText(""); await resource.reload(); }
  }
  return <Card title={`销售线程 · ${selection.id}`}><LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />{resource.data && !resource.error && <>
    <Messages items={asItems<Message>(resource.data.messages)} />
    <hr /><Field label="以管理员身份代发消息"><Textarea value={text} onChange={(e) => setText(e.target.value)} placeholder="输入将真实发送到当前会话的内容" /></Field><Button disabled={action.busy || !text.trim()} onClick={() => void operate("messages", { text }, "消息已发送")}>发送消息</Button>
    
    {<SalesActionBox accountId={String((resource.data as Data)?.account_id ?? "")} />}
    <details><summary>查看原始会话数据</summary><Json value={resource.data} /></details>
  </>}</Card>;
}
