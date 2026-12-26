import { useState } from "react";
import { api } from "@salebot/api-client";
import { useAuth } from "@salebot/auth";
import { Button, Card, Field, Input } from "@salebot/ui";
import { Feedback, Page, useAction } from "@salebot/ui";

export default function ProfilePage() {
  const { account, refresh, logout } = useAuth();
  const [displayName, setDisplayName] = useState(account?.display_name ?? "");
  const [email, setEmail] = useState(account?.email ?? "");
  const [phone, setPhone] = useState(account?.phone ?? "");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const profileAction = useAction();
  const passwordAction = useAction();

  async function saveProfile() {
    const result = await profileAction.run(() => api.patch("/auth/profile", { display_name: displayName, email, phone }), "资料已更新");
    if (result) await refresh();
  }
  async function changePassword() {
    const result = await passwordAction.run(() => api.post("/auth/password", { old_password: oldPassword, new_password: newPassword }), "密码已修改，请重新登录");
    if (result) { setOldPassword(""); setNewPassword(""); }
  }

  return <Page title="个人资料" description="维护联系方式与登录密码">
    <div className="two-columns">
      <Card title="基本资料"><Feedback error={profileAction.error} message={profileAction.message} />
        <Field label="显示名称"><Input value={displayName} onChange={(e) => setDisplayName(e.target.value)} required /></Field>
        <Field label="邮箱"><Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
        <Field label="手机号"><Input value={phone} onChange={(e) => setPhone(e.target.value)} /></Field>
        <Button disabled={profileAction.busy || !displayName.trim()} onClick={() => void saveProfile()}>{profileAction.busy ? "保存中…" : "保存资料"}</Button>
      </Card>
      <Card title="修改密码"><Feedback error={passwordAction.error} message={passwordAction.message} />
        <Field label="原密码"><Input type="password" value={oldPassword} onChange={(e) => setOldPassword(e.target.value)} autoComplete="current-password" /></Field>
        <Field label="新密码（至少 10 位且包含数字）"><Input type="password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} autoComplete="new-password" /></Field>
        <Button disabled={passwordAction.busy || !oldPassword || newPassword.length < 10} onClick={() => void changePassword()}>修改密码</Button>
      </Card>
    </div>
    <Card title="当前会话"><p>账号：{account?.username}　角色：{account?.roles.join("、")}</p><Button variant="danger" onClick={() => void logout()}>退出登录</Button></Card>
  </Page>;
}
