import { Outlet } from "react-router-dom";
import { useAuth } from "@salebot/auth";
import { AppShell, type NavSection } from "@salebot/ui";

const SECTIONS: NavSection[] = [
  {
    key: "review", title: "候选审核", defaultOpen: true,
    items: [
      { to: "/queue", label: "待审核队列", icon: "queue" },
      { to: "/auto", label: "自动通过与质检", icon: "eval" },
      { to: "/history", label: "审核历史", icon: "audit" },
      { to: "/stats", label: "审核统计", icon: "chart" },
    ],
  },
  { key: "account", title: "账户", items: [{ to: "/profile", label: "个人资料", icon: "profile" }] },
];

export default function ReviewerLayout() {
  const { account, logout } = useAuth();
  return (
    <AppShell brand="SaleBot 审核台" sections={SECTIONS} account={`${account?.display_name ?? ""} · 审核员`} onLogout={() => void logout()}>
      <Outlet />
    </AppShell>
  );
}
