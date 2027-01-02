import { useEffect, useState, type FormEvent } from "react";
import { Button, Card, Field, Input } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import { ErrorMessage, SuccessMessage, errorText } from "../../../shared/message";
import { clearLocalUserData, getLocalDataSummary, pruneExpiredLocalData } from "../../../shared/localData";

export default function ProfilePage() {
  const { account, refresh, logout } = useAuth();
  const [displayName, setDisplayName] = useState(account?.display_name ?? "");
  const [email, setEmail] = useState(account?.email ?? "");
  const [phone, setPhone] = useState(account?.phone ?? "");
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [localData, setLocalData] = useState({ draftCount: 0, buyNow: false });

  async function refreshLocalData() {
    await pruneExpiredLocalData();
    setLocalData(await getLocalDataSummary(account?.id));
  }

  useEffect(() => {
    void refreshLocalData();
  }, [account?.id]);

  async function clearLocal() {
    await clearLocalUserData(account?.id);
    setLocalData(await getLocalDataSummary(account?.id));
    setNotice("本机草稿与立即购买临时数据已清除");
  }

  async function handleLogout() {
    await clearLocalUserData(account?.id);
    await logout();
  }

  async function saveProfile(event: FormEvent) {
    event.preventDefault();
    setSaving(true); setError(""); setNotice("");
    try {
      await api.patch("/auth/profile", { display_name: displayName, email, phone });
      await refresh();
      setNotice("个人资料已保存");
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

  return (
    <div>
      <div className="app-page-title"><div><h1>个人资料</h1><p>管理联系方式、登录密码与当前账号。</p></div><Button variant="danger" onClick={() => void handleLogout()}>退出登录</Button></div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <Card title="账号信息"><div className="app-grid-3"><div><span className="app-muted">登录账号</span><p><strong>{account?.username}</strong></p></div><div><span className="app-muted">账号编号</span><p>{account?.id}</p></div><div><span className="app-muted">当前角色</span><p>{account?.roles.join("、")}</p></div></div></Card>
      <Card title="本机数据">
        <p className="app-muted">聊天草稿与“立即购买”临时数据只保存在当前浏览器，不会进入服务端导出；草稿最多保留 7 天，退出登录会清除。</p>
        <div className="app-list">
          <div className="app-list-item">
            <div className="app-list-main"><strong>聊天草稿</strong><p>{localData.draftCount ? `当前账号有 ${localData.draftCount} 条未发送草稿` : "当前账号没有未发送草稿"}</p></div>
            <Button variant="secondary" disabled={!localData.draftCount && !localData.buyNow} onClick={() => void clearLocal()}>清除本机数据</Button>
          </div>
          <div className="app-list-item">
            <div className="app-list-main"><strong>立即购买临时数据</strong><p>{localData.buyNow ? "当前标签页有一条商品规格选择记录" : "当前标签页没有临时记录"}</p></div>
          </div>
        </div>
      </Card>
      <div className="profile-grid">
        <Card title="基本资料"><form onSubmit={saveProfile}><Field label="显示名称"><Input required value={displayName} onChange={(event) => setDisplayName(event.target.value)} /></Field><Field label="邮箱"><Input type="email" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@example.com" /></Field><Field label="手机号"><Input value={phone} onChange={(event) => setPhone(event.target.value)} placeholder="用于接收服务通知" /></Field><Button type="submit" disabled={saving || !displayName.trim()}>{saving ? "保存中…" : "保存资料"}</Button></form></Card>
        <Card title="修改密码"><form onSubmit={changePassword}><Field label="当前密码"><Input required type="password" autoComplete="current-password" value={oldPassword} onChange={(event) => setOldPassword(event.target.value)} /></Field><Field label="新密码"><Input required minLength={8} type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder="至少 8 位" /></Field><Field label="确认新密码"><Input required type="password" autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} /></Field><Button type="submit" disabled={saving || !oldPassword || !newPassword}>修改密码</Button></form></Card>
      </div>
    </div>
  );
}
