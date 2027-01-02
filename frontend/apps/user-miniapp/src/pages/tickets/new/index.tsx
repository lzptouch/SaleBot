import { Button, Input, Text, Textarea, View } from "@tarojs/components";
import Taro from "@tarojs/taro";
import { useState } from "react";

import { createTicket } from "@/shared/api";
import "@/styles/commerce.scss";

const PRIORITIES = [
  { value: "low", label: "低" },
  { value: "normal", label: "普通" },
  { value: "high", label: "高" },
];

export default function NewTicketPage() {
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [priority, setPriority] = useState("normal");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async () => {
    if (!title.trim()) {
      setError("请填写工单标题");
      return;
    }
    if (!content.trim()) {
      setError("请说明问题现象与期望处理方式");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const ticket = await createTicket({ title: title.trim(), content: content.trim(), priority });
      void Taro.redirectTo({ url: `/pages/tickets/detail/index?id=${encodeURIComponent(ticket.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "工单创建失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">NEW TICKET</Text>
      <Text className="shop-title">新建工单</Text>
      <Text className="commerce-subtitle">请描述问题、订单号或商品名称，便于人工顾问跟进</Text>
      <Text className="field-label" style={{ marginTop: "24px" }}>标题</Text>
      <Input className="field-input" value={title} placeholder="一句话概括问题" onInput={(event) => setTitle(event.detail.value)} />
      <Text className="field-label" style={{ marginTop: "20px" }}>问题描述</Text>
      <Textarea className="field-input" style={{ height: "240px", paddingTop: "18px" }} value={content} placeholder="请尽量说明订单号、发生时间和期望处理方式" onInput={(event) => setContent(event.detail.value)} />
      <Text className="field-label" style={{ marginTop: "20px" }}>优先级</Text>
      <View className="spec-list">
        {PRIORITIES.map((item) => (
          <Text key={item.value} className={`spec-chip ${priority === item.value ? "is-active" : ""}`} onClick={() => setPriority(item.value)}>{item.label}</Text>
        ))}
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="primary-button" style={{ marginTop: "26px" }} loading={busy} disabled={busy} onClick={() => void submit()}>提交工单</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
