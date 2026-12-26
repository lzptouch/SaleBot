import { Outlet } from "react-router-dom";
import { AppShell, type NavSection } from "@salebot/ui";
import { useAuth } from "@salebot/auth";
import UserRealtimeProvider, { useUserRealtime } from "../shared/realtime/UserRealtimeProvider";

function UserShell() {
  const { account, logout } = useAuth();
  const { summary } = useUserRealtime();
  const unread = summary?.total_unread ?? 0;
  const sections: NavSection[] = [
    { key: "home", items: [{ to: "/", label: "首页", icon: "home" }] },
    { key: "mall", items: [{ to: "/mall", label: "商城", icon: "shop" }] },
    {
      key: "services", title: "智能服务", defaultOpen: true,
      items: [
        { to: "/messages", label: "消息中心", icon: "chat", badge: unread > 0 ? (unread > 99 ? "99+" : unread) : undefined },
      ],
    },
    {
      key: "tickets", title: "我的事务", defaultOpen: true,
      items: [
        { to: "/tickets", label: "我的工单", icon: "ticket" },
        { to: "/help", label: "帮助中心", icon: "book" },
      ],
    },
    { key: "account", title: "账户", items: [{ to: "/profile", label: "个人资料", icon: "profile" }] },
  ];
  return (
    <AppShell brand="SaleBot 用户中心" sections={sections} account={`${account?.display_name ?? ""} · ${account?.username ?? ""}`} onLogout={() => void logout()}>
      <Outlet />
    </AppShell>
  );
}

export default function UserLayout() {
  return (
    <UserRealtimeProvider>
      <UserShell />
    </UserRealtimeProvider>
  );
}
