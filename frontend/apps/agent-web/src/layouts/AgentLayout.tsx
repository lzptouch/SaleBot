import { useEffect, useState } from "react";
import { Outlet } from "react-router-dom";
import { AppShell, Badge, type NavSection } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import { SaleBotSocket, type WsStatus } from "@salebot/ws-client";
import { AssignmentDialog } from "../components/AssignmentDialog";

const SECTIONS: NavSection[] = [
  {
    key: "reception", title: "接待", defaultOpen: true,
    items: [
      { to: "/inbox", label: "工作台", icon: "chat" },
      { to: "/queue", label: "排队", icon: "queue" },
    ],
  },
  {
    key: "tasks", title: "任务", defaultOpen: true,
    items: [
      { to: "/tickets", label: "工单", icon: "ticket" },
      { to: "/performance", label: "绩效", icon: "chart" },
    ],
  },
  { key: "account", title: "账户", items: [{ to: "/profile", label: "资料", icon: "profile" }] },
];

export default function AgentLayout() {
  const { account, logout } = useAuth();
  const [wsStatus, setWsStatus] = useState<WsStatus>("connecting");
  const [heartbeatLost, setHeartbeatLost] = useState(false);

  useEffect(() => {
    if (!account?.id) return;
    let failures = 0;
    let disposed = false;
    void api.post("/agent/presence", { status: "online" }).catch(() => undefined);
    const beat = async () => {
      try {
        await api.post("/agent/heartbeat", {});
        failures = 0;
        if (!disposed) setHeartbeatLost(false);
      } catch {
        failures += 1;
        if (!disposed && failures >= 2) setHeartbeatLost(true);
      }
    };
    void beat();
    const heartbeatTimer = window.setInterval(() => void beat(), 20_000);
    const socket = new SaleBotSocket();
    const offStatus = socket.onStatus((status) => {
      setWsStatus(status);
      window.dispatchEvent(new CustomEvent("salebot:ws-status", { detail: status }));
    });
    const offAll = socket.on("*", (event) => {
      window.dispatchEvent(new CustomEvent("salebot:agent-event", { detail: event }));
    });
    socket.connect();
    return () => {
      disposed = true;
      window.clearInterval(heartbeatTimer);
      offStatus();
      offAll();
      socket.close();
    };
  }, [account?.id]);

  return (
    <AppShell
      brand="SaleBot 客服工作台"
      account={`${account?.display_name ?? ""} · 工号 ${account?.work_no ?? "—"}`}
      onLogout={() => void logout()}
      sections={SECTIONS}
      actions={
        <div className="toolbar">
          <Badge tone={wsStatus === "online" ? "green" : "default"}>{wsStatus === "online" ? "实时已连接" : "实时重连中"}</Badge>
          {heartbeatLost && <Badge tone="red">心跳中断</Badge>}
        </div>
      }
    >
      <Outlet />
      <AssignmentDialog />
    </AppShell>
  );
}

