import { useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card, Feedback, Field, Input, Json, Page, useAction } from "@salebot/ui";
export function PrivacyPage() {
  const [accountId, setAccountId] = useState("");
  const [confirmToken, setConfirmToken] = useState("");
  const [exported, setExported] = useState<unknown>(null);
  const [eraseResult, setEraseResult] = useState<unknown>(null);
  const exportAction = useAction();
  const eraseAction = useAction();
  const expected = `ERASE:${accountId}`;
  async function exportData() { const result = await exportAction.run(() => api.get(`/admin/privacy/export?account_id=${encodeURIComponent(accountId)}`), "隐私数据导出完成"); if (result !== undefined) setExported(result); }
  async function erase() {
    if (confirmToken !== expected || !accountId) { eraseAction.setError(`请输入完整确认令牌 ${expected}`); return; }
    if (!window.confirm(`二次确认：将不可恢复地清除账号 ${accountId} 的隐私数据，是否继续？`)) return;
    const result = await eraseAction.run(() => api.post("/admin/privacy/erase", { account_id: accountId, confirm_token: confirmToken }), "账号隐私数据已清除");
    if (result !== undefined) { setEraseResult(result); setConfirmToken(""); }
  }
  return <Page title="隐私与数据主体请求" description="导出账号隐私数据；清除操作需要确认令牌和二次确认">
    <Card title="账号隐私操作"><Field label="账号 ID"><Input value={accountId} onChange={(e) => { setAccountId(e.target.value); setConfirmToken(""); }} placeholder="acc_..." /></Field><Feedback error={exportAction.error} message={exportAction.message} /><Button disabled={exportAction.busy || !accountId.trim()} onClick={() => void exportData()}>导出隐私数据</Button>{exported !== null && <div className="inline-result"><Json value={exported} /></div>}</Card>
    <Card title="不可恢复的数据清除"><div className="notice warning">此操作不可撤销。确认令牌必须为 ERASE:账号ID，点击后还需在浏览器中再次确认。</div><Field label={`确认令牌（${expected || "ERASE:"}）`}><Input value={confirmToken} onChange={(e) => setConfirmToken(e.target.value)} placeholder={expected} autoComplete="off" /></Field><Feedback error={eraseAction.error} message={eraseAction.message} /><Button variant="danger" disabled={eraseAction.busy || !accountId || confirmToken !== expected} onClick={() => void erase()}>二次确认并清除</Button>{eraseResult !== null && <Json value={eraseResult} />}</Card>
  </Page>;
}

