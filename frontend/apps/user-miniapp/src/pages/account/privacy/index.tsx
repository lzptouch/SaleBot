import { Button, Text, View } from "@tarojs/components";
import Taro from "@tarojs/taro";
import { useState } from "react";

import { PRIVACY_VERSION, STORAGE_KEYS } from "@/shared/config";
import "@/styles/auth.scss";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

const DATA_ITEMS = [
  ["账号与身份", "账号标识、手机号或邮箱（如已绑定）、登录设备标识、MFA 验证状态。"],
  ["交易与售后", "购物车、订单、收货信息、支付结果、退款申请与售后处理记录。"],
  ["服务与内容", "咨询文本、上传图片、工单、评价与必要的合规审核记录。"],
  ["设备与安全", "登录时间、设备/安装标识、会话与最小必要的安全审计日志。"],
];

export default function PrivacyPage() {
  const [status, setStatus] = useState("正在检查微信隐私授权状态…");
  const [localAccepted, setLocalAccepted] = useState(() => {
    try {
      return Taro.getStorageSync(STORAGE_KEYS.privacy) === PRIVACY_VERSION;
    } catch {
      return false;
    }
  });

  const check = () => {
    try {
      Taro.getPrivacySetting({
        success: (result) => {
          setStatus(result.needAuthorization ? `需要同意《${result.privacyContractName || "用户隐私保护指引"}》` : "微信隐私授权已满足");
        },
        fail: () => setStatus("当前微信版本不支持或未配置隐私保护指引"),
      });
    } catch {
      setStatus("当前环境不支持微信隐私授权检查");
    }
  };

  const accept = () => {
    try {
      Taro.setStorageSync(STORAGE_KEYS.privacy, PRIVACY_VERSION);
    } catch {
      // 本地记录失败不影响用户在微信协议层面的确认。
    }
    setLocalAccepted(true);
    setStatus("已完成当前版本的隐私授权");
    void Taro.showToast({ title: "已同意", icon: "success" });
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">PRIVACY</Text>
      <Text className="shop-title">隐私说明</Text>
      <Text className="commerce-subtitle">隐私政策版本 {PRIVACY_VERSION} · 只收集完成服务所必需的信息</Text>

      <View className="card shop-notice" style={{ marginTop: "28px" }}>
        <Text>
          SaleBot 为完成登录、咨询、下单、支付、配送和售后处理而收集信息。微信身份仅用于登录绑定和支付，客户端不会获取或保存微信 session_key。
        </Text>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">我们收集哪些信息</Text>
        {DATA_ITEMS.map(([title, body]) => (
          <View key={title} className="profile-line" style={{ display: "block" }}>
            <Text className="profile-line__label">{title}</Text>
            <Text className="address-text">{body}</Text>
          </View>
        ))}
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">你的权利</Text>
        <Text className="address-text">你可以在“账号与安全”中修改密码、解绑微信、撤销全部设备会话或申请注销账号。注销申请有 7 天冷静期，期间可撤销；依法必须留存的交易与售后记录按适用法律处理。</Text>
        <Text className="address-text">你可以在微信“设置 → 隐私”中管理小程序隐私授权，也可以在小程序内通过下方按钮重新确认微信隐私保护指引。</Text>
        <Button className="primary-button" style={{ marginTop: "24px" }} openType="agreePrivacyAuthorization" onAgreePrivacyAuthorization={accept}>
          {localAccepted ? "已同意隐私保护指引" : "同意微信隐私保护指引"}
        </Button>
        <Button className="secondary-button" style={{ marginTop: "16px" }} onClick={check}>检查微信隐私授权状态</Button>
        <Text className="auth-note">{status}</Text>
        <Text className="auth-note">本地记录：{localAccepted ? `已同意版本 ${PRIVACY_VERSION}` : "尚未确认当前版本"}</Text>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">第三方与权限</Text>
        <Text className="address-text">微信登录、支付、订阅消息和内容安全由微信平台提供；SaleBot 使用自有服务器处理业务数据。相机/相册权限仅在你主动选择图片时申请，不会在启动时提前索取。</Text>
        <Text className="address-text">我们不会要求通讯录、位置或与交易无关的系统权限；分析、支付、订阅消息和内容审核均只发送完成对应场景所需的最小数据。</Text>
      </View>

      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateTo({ url: "/pages/account/security/index" })}>前往账号与安全</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
