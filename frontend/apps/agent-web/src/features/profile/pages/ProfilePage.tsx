import { useEffect, useState, type FormEvent } from "react";
import { Button, Card, Field, Input } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import { ErrorMessage, SuccessMessage, errorText, type AnyRecord } from "../../../shared/message";

export default function ProfilePage() {
  const { account, refresh, logout } = useAuth();
  const [displayName, setDisplayName] = useState(account?.display_name ?? "");
  const [email, setEmail] = useState(account?.email ?? "");
  const [phone, setPhone] = useState(account?.phone ?? "");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [online, setOnline] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!account?.id) return;
    void api.get<AnyRecord[]>("/agent/online-agents").then((agents) => setOnline(agents.find((item) => item.id === account.id)?.presence === "online")).catch((err) => setError(errorText(err, "在线状态加载失败")));
  }, [account?.id]);

  async function saveProfile(event: FormEvent) {
    event.preventDefault();
    setSaving(true); setError(""); setNotice("");
    try {
      await api.patch("/auth/profile", { display_name: displayName, email, phone });
      await refresh(); setNotice("个人资料已保存");
    } catch (err) {
      setError(errorText(err, "资料保存失败"));
    } finally {
      setSaving(false);
    }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    setError(""); setNotice("");
    if (newPassword !== confirmPassword) { setError("两次输入的新密码不一致"); return; }
    setSaving(true);
    try {
      await api.post("/auth/password", { old_password: oldPassword, new_password: newPassword });
      setOldPassword(""); setNewPassword(""); setConfirmPassword("");
      setNotice("密码修改成功，请使用新密码重新登录");
    } catch (err) {
      setError(errorText(err, "密码修改失败"));
    } finally {
      setSaving(false);
    }
  }

  async function togglePresence() {
    const next = !online;
    setSaving(true); setError(""); setNotice("");
    try {
      await api.post("/agent/presence", { online: next });
      setOnline(next); setNotice(next ? "已上线，可以接收新任务" : "已离线，系统将停止分配新任务");
    } catch (err) {
      setError(errorText(err, "在线状态切换失败"));
    } finally {
      setSaving(false);
    }
  }

  return <div><div className="app-page-title"><div><h1>个人资料与状态</h1><p>维护客服资料，并控制系统是否向您分配新任务。</p></div><Button variant="danger" onClick={() => void logout()}>退出登录</Button></div><ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage><Card title="接待状态"><div className="presence"><span className={`presence-dot ${online ? "online" : ""}`} /><div><strong>{online ? "在线接待中" : "当前离线"}</strong><p className="app-muted">{online ? "系统可将排队任务分配给您" : "上线后才能接收转接与新任务"}</p></div><Button variant={online ? "danger" : "primary"} disabled={saving} onClick={() => void togglePresence()}>{online ? "切换为离线" : "切换为在线"}</Button></div></Card><Card title="账号信息"><div className="app-grid-4"><div><span className="app-muted">登录账号</span><p><strong>{account?.username}</strong></p></div><div><span className="app-muted">客服工号</span><p>{account?.work_no || "—"}</p></div><div><span className="app-muted">账号编号</span><p>{account?.id}</p></div><div><span className="app-muted">当前角色</span><p>{account?.roles.join("、")}</p></div></div></Card><div className="profile-grid"><Card title="基本资料"><form onSubmit={saveProfile}><Field label="显示名称"><Input required value={displayName} onChange={(event) => setDisplayName(event.target.value)} /></Field><Field label="邮箱"><Input type="email" value={email} onChange={(event) => setEmail(event.target.value)} /></Field><Field label="手机号"><Input value={phone} onChange={(event) => setPhone(event.target.value)} /></Field><Button type="submit" disabled={saving || !displayName.trim()}>保存资料</Button></form></Card><Card title="修改密码"><form onSubmit={changePassword}><Field label="当前密码"><Input required type="password" autoComplete="current-password" value={oldPassword} onChange={(event) => setOldPassword(event.target.value)} /></Field><Field label="新密码"><Input required minLength={8} type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} /></Field><Field label="确认新密码"><Input required type="password" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /></Field><Button type="submit" disabled={saving || !oldPassword || !newPassword}>修改密码</Button></form></Card></div></div>;
}
