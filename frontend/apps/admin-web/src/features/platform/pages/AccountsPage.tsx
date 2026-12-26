import { useEffect, useState } from "react";
import { api } from "@salebot/api-client";
import { Button, Card, Field, Input } from "@salebot/ui";
import { ActionForm, asItems, Data, DetailGrid, Feedback, Json, LoadingError, Page, RecordTable, Status, time, useAction, useResource } from "@salebot/ui";

const roles = ["user", "agent", "reviewer", "admin"];
function AccountDetail({ id, onChanged }: { id: string; onChanged: () => Promise<void> }) {
  const resource = useResource<Data>(`/admin/accounts/${encodeURIComponent(id)}`);
  const action = useAction();
  const account = (resource.data?.account || resource.data || {}) as Data;
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [primaryRole, setPrimaryRole] = useState("user");
  const [selectedRoles, setSelectedRoles] = useState<string[]>(["user"]);
  const [temporaryPassword, setTemporaryPassword] = useState("");
  const [blacklistReason, setBlacklistReason] = useState("");
  useEffect(() => { if (account.id) { setDisplayName(account.display_name || ""); setEmail(""); setPhone(""); setPrimaryRole(account.primary_role || "user"); setSelectedRoles(account.roles || [account.primary_role || "user"]); } }, [account.id]);
  async function operate(path: string, body: unknown, method: "post" | "patch" = "post") {
    const result = await action.run(() => method === "patch" ? api.patch<Data>(`/admin/accounts/${encodeURIComponent(id)}${path}`, body) : api.post<Data>(`/admin/accounts/${encodeURIComponent(id)}${path}`, body), "账号操作已完成");
    if (result) { if (result.temporary_password) setTemporaryPassword(result.temporary_password); await resource.reload(); await onChanged(); }
  }
  function toggleRole(role: string) {
    const next = selectedRoles.includes(role) ? selectedRoles.filter((item) => item !== role) : [...selectedRoles, role];
    setSelectedRoles(next); if (!next.includes(primaryRole)) setPrimaryRole(next[0] || "user");
  }
  async function setBlacklist(blacklisted: boolean) {
    const result = await action.run(
      () => blacklisted
        ? api.post<Data>(`/admin/customers/${encodeURIComponent(id)}/blacklist`, { reason: blacklistReason })
        : api.post<Data>(`/admin/customers/${encodeURIComponent(id)}/unblacklist`, {}),
      blacklisted ? "已加入黑名单" : "已解除黑名单",
    );
    if (result) { setBlacklistReason(""); await resource.reload(); await onChanged(); }
  }
  return <Card title={`账号详情 · ${id}`} actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新详情</Button>}><LoadingError loading={resource.loading} error={resource.error} /><Feedback error={action.error} message={action.message} />{resource.data && !resource.error && <>
    <DetailGrid data={account} keys={[["id", "账号 ID"], ["username", "登录名"], ["primary_role", "主角色"], ["status", "状态"], ["work_no", "工号"], ["created_at", "创建时间"]]} />
    <div className="two-columns"><div><Field label="显示名称"><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} /></Field><Field label={`邮箱（当前 ${account.email || "未填写"}，留空不修改）`}><Input value={email} placeholder={account.email || "输入新邮箱"} onChange={(e) => setEmail(e.target.value)} /></Field><Field label={`手机号（当前 ${account.phone || "未填写"}，留空不修改）`}><Input value={phone} placeholder={account.phone || "输入新手机号"} onChange={(e) => setPhone(e.target.value)} /></Field></div><div><span>角色（user 不可与内部角色混用）</span><div className="permission-grid">{roles.map((role) => <label key={role}><input type="checkbox" checked={selectedRoles.includes(role)} onChange={() => toggleRole(role)} />{role}</label>)}</div><Field label="主角色"><select className="sb-input" value={primaryRole} onChange={(e) => setPrimaryRole(e.target.value)}>{selectedRoles.map((role) => <option key={role}>{role}</option>)}</select></Field></div></div>
    <div className="toolbar"><Button disabled={action.busy || !selectedRoles.length} onClick={() => void operate("", { display_name: displayName, ...(email.trim() ? { email: email.trim() } : {}), ...(phone.trim() ? { phone: phone.trim() } : {}), roles: selectedRoles, primary_role: primaryRole }, "patch")}>保存资料与角色</Button><Button variant="secondary" disabled={action.busy} onClick={() => void operate("/enable", {})}>启用</Button><Button variant="danger" disabled={action.busy} onClick={() => void operate("/disable", {})}>停用</Button><Button variant="secondary" disabled={action.busy} onClick={() => void operate("/reset-password", {})}>重置密码</Button><Button variant="secondary" disabled={action.busy} onClick={() => void operate("/logout-all", {})}>注销全部会话</Button></div>
    <div className="filters"><Field label="拉黑原因"><Input value={blacklistReason} onChange={(e) => setBlacklistReason(e.target.value)} placeholder="风险原因，必填" /></Field><Button variant="danger" disabled={action.busy || !blacklistReason.trim()} onClick={() => void setBlacklist(true)}>加入黑名单</Button><Button variant="secondary" disabled={action.busy} onClick={() => void setBlacklist(false)}>解除黑名单</Button></div>
    {temporaryPassword && <div className="notice warning">临时密码：<code>{temporaryPassword}</code>，请立即安全转交用户。</div>}<Json value={resource.data} />
  </>}</Card>;
}

export default function AccountsPage() {
  const [role, setRole] = useState("");
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const query = new URLSearchParams({ ...(role ? { role } : {}), ...(status ? { status } : {}) }).toString();
  const resource = useResource<Data>(`/admin/accounts${query ? `?${query}` : ""}`);
  const items = asItems(resource.data);
  return <Page title="人员与账号" description="创建账号、筛选人员并管理角色、状态及登录会话" actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新列表</Button>}>
    <div className="filters"><Field label="主角色"><select className="sb-input" value={role} onChange={(e) => setRole(e.target.value)}><option value="">全部角色</option>{roles.map((item) => <option key={item}>{item}</option>)}</select></Field><Field label="状态"><select className="sb-input" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">全部状态</option><option value="1">启用</option><option value="0">停用</option></select></Field></div>
    <ActionForm title="创建账号" submitLabel="创建" fields={[{ name: "username", label: "登录名", required: true }, { name: "display_name", label: "显示名称", required: true }, { name: "password", label: "初始密码", type: "password", initial: "SaleBot@2026", required: true }, { name: "email", label: "邮箱" }, { name: "primary_role", label: "角色", type: "select", initial: "user", options: roles.map((value) => ({ value, label: value })) }]} onSubmit={(values) => api.post("/admin/accounts", { ...values, roles: [values.primary_role] })} onSuccess={() => resource.reload()} />
    <Card title={`账号列表（${items.length}）`}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <RecordTable items={items} columns={[{ key: "username", label: "登录名" }, { key: "display_name", label: "姓名" }, { key: "primary_role", label: "主角色", render: (row) => <Status value={row.primary_role} /> }, { key: "status", label: "状态", render: (row) => <Status value={row.status} /> }, { key: "created_at", label: "创建时间", render: (row) => time(row.created_at) }]} onOpen={(row) => setSelected(row.id)} />}</Card>
    {selected && <AccountDetail key={selected} id={selected} onChanged={resource.reload} />}
  </Page>;
}
