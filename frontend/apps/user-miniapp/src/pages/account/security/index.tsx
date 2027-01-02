import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import {
  cancelAccountDeletion,
  changePassword,
  getDeletionStatus,
  getMe,
  getWechatBinding,
  requestAccountDeletion,
  revokeAllSessions,
  unbindWechat,
} from "@/shared/api";
import type { DeletionStatus, MeResponse, WechatBindingResponse } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { clearSession } from "@/shared/auth/session";
import "@/styles/auth.scss";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

export default function SecurityPage() {
  const [me, setMe] = useState<MeResponse | null>(null);
  const [binding, setBinding] = useState<WechatBindingResponse["binding"]>(null);
  const [deletion, setDeletion] = useState<DeletionStatus | null>(null);
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [profile, wechat, status] = await Promise.all([getMe(), getWechatBinding(), getDeletionStatus()]);
      setMe(profile);
      setBinding(wechat.binding);
      setDeletion(status);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "账号安全信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const relogin = () => {
    clearSession();
    void Taro.reLaunch({ url: "/pages/login/index" });
  };

  const run = async (key: string, action: () => Promise<unknown>, success: string) => {
    if (busy) return;
    setBusy(key);
    setError("");
    try {
      await action();
      void Taro.showToast({ title: success, icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败，请稍后重试");
    } finally {
      setBusy("");
    }
  };

  const updatePassword = async () => {
    if (newPassword.length < 8) {
      setError("新密码至少 8 位");
      return;
    }
    const result = await Taro.showModal({
      title: "修改密码",
      content: "修改成功后全部设备会话将失效，需要重新登录。",
      confirmText: "确认修改",
    });
    if (!result.confirm) return;
    setBusy("password");
    setError("");
    try {
      await changePassword(oldPassword, newPassword);
      relogin();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "修改密码失败");
      setBusy("");
    }
  };

  const logoutAll = async () => {
    const result = await Taro.showModal({
      title: "退出全部设备",
      content: "此操作会撤销手机 App、小程序及 Web 的所有会话。",
      confirmText: "退出全部",
    });
    if (!result.confirm) return;
    setBusy("revoke");
    try {
      await revokeAllSessions();
    } catch {
      // 即使网络异常也必须清理本地会话。
    }
    relogin();
  };

  const unbind = async () => {
    if (!currentPassword) {
      setError("解绑微信需要输入当前账号密码");
      return;
    }
    const result = await Taro.showModal({
      title: "解绑微信",
      content: "解绑后当前微信无法快捷登录，需要重新使用账号密码登录；已开启 MFA 的账号还需要动态码。",
      confirmText: "解绑",
    });
    if (!result.confirm) return;
    await run("unbind", () => unbindWechat(currentPassword, mfaCode.trim()), "已解绑微信");
  };

  const applyDeletion = async () => {
    if (!currentPassword) {
      setError("申请注销需要输入当前账号密码");
      return;
    }
    const result = await Taro.showModal({
      title: "申请注销账号",
      content: "提交后进入 7 天冷静期，期间可以撤销。存在未完成订单、售后、提现或工单时暂不能申请。确认继续吗？",
      confirmText: "申请注销",
    });
    if (!result.confirm) return;
    setBusy("delete");
    setError("");
    try {
      setDeletion(await requestAccountDeletion(currentPassword, reason.trim(), mfaCode.trim()));
      void Taro.showToast({ title: "注销申请已提交", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "注销申请失败");
    } finally {
      setBusy("");
    }
  };

  const cancelDeletion = async () => {
    const result = await Taro.showModal({ title: "撤销注销申请", content: "撤销后账号将保持正常使用。", confirmText: "撤销" });
    if (!result.confirm) return;
    await run("cancelDelete", async () => {
      setDeletion(await cancelAccountDeletion());
    }, "已撤销注销");
  };

  if (loading && !me) {
    return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载账号安全信息…</Text></View>;
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">ACCOUNT SECURITY</Text>
      <Text className="shop-title">账号与安全</Text>
      <Text className="commerce-subtitle">{me?.account.username || "SaleBot 账号"}</Text>

      <View className="profile-section card">
        <Text className="profile-section-title">登录与绑定</Text>
        <View className="profile-line"><Text className="profile-line__label">手机号</Text><Text className="profile-line__value">{me?.account.phone || "未绑定"}</Text></View>
        <View className="profile-line"><Text className="profile-line__label">邮箱</Text><Text className="profile-line__value">{me?.account.email || "未绑定"}</Text></View>
        <View className="profile-line"><Text className="profile-line__label">微信小程序</Text><Text className="profile-line__value">{binding?.status === "on" ? `已绑定 ${binding.openid}` : "未绑定"}</Text></View>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">敏感操作验证</Text>
        <Text className="auth-note" style={{ marginTop: 0 }}>解绑微信、申请注销需要当前密码；如账号已开启 MFA，还需填写 6 位动态码。</Text>
        <View className="auth-field">
          <Text className="field-label">当前密码</Text>
          <Input className="field-input" password value={currentPassword} placeholder="当前登录密码" onInput={(event) => setCurrentPassword(event.detail.value)} />
        </View>
        <View className="auth-field">
          <Text className="field-label">MFA 动态码（如已开启）</Text>
          <Input className="field-input" type="number" maxlength={6} value={mfaCode} placeholder="6 位动态码" onInput={(event) => setMfaCode(event.detail.value)} />
        </View>
        {binding?.status === "on" ? (
          <Button className="secondary-button" style={{ marginTop: "20px" }} loading={busy === "unbind"} disabled={Boolean(busy)} onClick={() => void unbind()}>解绑微信</Button>
        ) : null}
        <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateTo({ url: "/pages/account/privacy/index" })}>查看隐私说明</Button>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">修改登录密码</Text>
        <View className="auth-field">
          <Text className="field-label">原密码</Text>
          <Input className="field-input" password value={oldPassword} placeholder="请输入原密码" onInput={(event) => setOldPassword(event.detail.value)} />
        </View>
        <View className="auth-field">
          <Text className="field-label">新密码（至少 8 位）</Text>
          <Input className="field-input" password value={newPassword} placeholder="请输入新密码" onInput={(event) => setNewPassword(event.detail.value)} />
        </View>
        <Button className="primary-button" style={{ marginTop: "22px" }} loading={busy === "password"} disabled={Boolean(busy)} onClick={() => void updatePassword()}>修改密码</Button>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">登录设备</Text>
        <Text className="auth-note" style={{ marginTop: 0 }}>发现异常登录时，可撤销当前账号在所有设备上的会话。</Text>
        <Button className="ghost-button" style={{ marginTop: "20px" }} loading={busy === "revoke"} disabled={Boolean(busy)} onClick={() => void logoutAll()}>退出全部设备</Button>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">账号注销</Text>
        {!deletion ? (
          <Text className="auth-note">账户状态加载中…</Text>
        ) : deletion.status === "pending" ? (
          <>
            <Text className="error-text">注销申请已提交，冷静期至 {deletion.scheduled_for || "—"}。期间可撤销。</Text>
            {deletion.blockers?.length ? <Text className="address-text" style={{ marginTop: "14px" }}>当前阻断项：{deletion.blockers.map((item) => item.label || item.kind).join("、")}</Text> : null}
            <Button className="secondary-button" style={{ marginTop: "20px" }} loading={busy === "cancelDelete"} disabled={Boolean(busy)} onClick={() => void cancelDeletion()}>撤销注销申请</Button>
          </>
        ) : (
          <>
            <Text className="auth-note" style={{ marginTop: 0 }}>注销后账号资料将被清理或匿名化，订单、退款等依法必须留存的记录按隐私政策处理。提交后有 7 天冷静期。</Text>
            <Text className="field-label" style={{ marginTop: "20px" }}>注销原因（可选）</Text>
            <Input className="field-input" value={reason} placeholder="告诉我们注销原因" onInput={(event) => setReason(event.detail.value)} />
            {deletion.blockers?.length ? (
              <View style={{ marginTop: "18px" }}>
                <Text className="field-label">暂不能申请，存在以下未完成事项</Text>
                {deletion.blockers.map((item) => (
                  <Text key={item.kind || item.label} className="address-text">· {item.label || item.kind}：{item.action || "请先处理"}</Text>
                ))}
              </View>
            ) : null}
            <Button className="ghost-button" style={{ marginTop: "20px" }} loading={busy === "delete"} disabled={Boolean(busy) || !deletion.can_request} onClick={() => void applyDeletion()}>申请注销账号</Button>
          </>
        )}
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
