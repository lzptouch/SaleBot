import type { Selection } from "../../../shared/ConversationList";
import { useState } from "react";
import { api } from "@salebot/api-client";
import { asItems, Badge, Button, Card, Field, Feedback, Input, Json, LoadingError, Messages, Textarea, useAction, useResource, type Data } from "@salebot/ui";
import type { Message } from "@salebot/types";

export function ServiceSessionDetail({ selection }: { selection: Selection }) {
  const base = `/admin/service/sessions/${encodeURIComponent(selection.id)}`;
  const resource = useResource<Data>(base);
  const action = useAction();
  const [text, setText] = useState("");
  const [reason, setReason] = useState("管理员强制结束");
  const [targetId, setTargetId] = useState("");
  async function operate(suffix: string, body: Data, success: string) {
    const result = await action.run(() => api.post(`${base}/${suffix}`, body), success);
    if (result) { setText(""); await resource.reload(); }
  }
  return <Card title={`客服会话 · ${selection.id}`}><LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />{resource.data && !resource.error && <>
    <Messages items={asItems<Message>(resource.data.messages)} />
    <hr /><Field label="以管理员身份代发消息"><Textarea value={text} onChange={(e) => setText(e.target.value)} placeholder="输入将真实发送到当前会话的内容" /></Field><Button disabled={action.busy || !text.trim()} onClick={() => void operate("messages", { text }, "消息已发送")}>发送消息</Button>
    {<><hr /><div className="two-columns"><div><Field label="强制结束原因"><Input value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Button variant="danger" disabled={action.busy || !reason.trim()} onClick={() => void operate("force-close", { reason }, "会话已强制结束")}>强制结束会话</Button></div><div><Field label="转接目标客服账号 ID"><Input value={targetId} onChange={(e) => setTargetId(e.target.value)} placeholder="acc_..." /></Field><Button variant="secondary" disabled={action.busy || !targetId.trim()} onClick={() => void operate("transfer", { target_id: targetId }, "会话已转接")}>转接会话</Button></div></div><Button variant="secondary" disabled={action.busy} onClick={() => void operate("return-ai", {}, "会话已交还 AI")}>交还 AI</Button></>}
    
    <details><summary>查看原始会话数据</summary><Json value={resource.data} /></details>
  </>}</Card>;
}
