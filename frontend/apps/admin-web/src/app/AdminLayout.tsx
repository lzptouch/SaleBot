import { useEffect, useMemo, useState } from "react";
import { Outlet } from "react-router-dom";
import { useAuth } from "@salebot/auth";
import { api } from "@salebot/api-client";
import { AppShell, Spinner, type NavSection } from "@salebot/ui";

export default function AdminLayout() {
  const { account, logout } = useAuth();
  const [pendingCount, setPendingCount] = useState<number | undefined>(undefined);

  useEffect(() => {
    let disposed = false;
    api.get<Array<{ status?: string }>>("/admin/candidates?status=pending")
      .then((rows) => { if (!disposed) setPendingCount(rows.length); })
      .catch(() => undefined);
    return () => { disposed = true; };
  }, []);

  const sections = useMemo<NavSection[]>(() => [
    { key: "overview", items: [{ to: "/dashboard", label: "总览", icon: "dashboard" }] },
    {
      key: "service", title: "客服服务", defaultOpen: true,
      items: [
        { to: "/conversations?domain=service", label: "客服会话", icon: "chat", permission: "monitor:read" },
        { to: "/tickets", label: "工单管理", icon: "ticket", permission: "ticket:read" },
        { to: "/assignments", label: "排队分配", icon: "assign", permission: "monitor:read" },
        { to: "/help", label: "帮助与 SLA", icon: "help", permission: "monitor:read" },
        { to: "/csat", label: "满意度", icon: "csat", permission: "csat:read" },
        { to: "/monitor", label: "实时监控", icon: "monitor", permission: "monitor:read" },
      ],
    },
    {
      key: "sales", title: "销售服务", defaultOpen: true,
      items: [
        { to: "/conversations?domain=sales", label: "销售会话", icon: "chat", permission: "sales:thread.read.all" },
        { to: "/candidates", label: "候选审核", icon: "candidate", permission: "candidate:read", badge: pendingCount || undefined },
        { to: "/pipeline", label: "管道看板", icon: "eval", permission: "sales:thread.read.all" },
        { to: "/eval", label: "模型评测", icon: "eval", permission: "eval:manage" },
        { to: "/compliance", label: "合规复核", icon: "shield", permission: "compliance:read" },
      ],
    },
    {
      key: "vision", title: "图像分析", defaultOpen: true,
      items: [
        { to: "/image-records", label: "分析记录", icon: "image", permission: "image:read" },
        { to: "/image-logs", label: "审计日志", icon: "audit", permission: "image:read" },
        { to: "/image-monitor", label: "运行监控", icon: "monitor", permission: "image:read" },
      ],
    },
    {
      key: "mall", title: "商城运营", defaultOpen: true,
      items: [
        { to: "/mall", label: "交易看板", icon: "shop", permission: "mall:stats.read" },
        { to: "/mall/products", label: "商品与库存", icon: "shop", permission: "mall:product.manage" },
        { to: "/mall/orders", label: "订单履约", icon: "shop", permission: "mall:order.read.all" },
        { to: "/mall/operations", label: "运营与营销", icon: "shop", permission: "mall:product.manage" },
        { to: "/mall/assets", label: "会员资产与支付", icon: "shop", permission: "mall:member.manage" },
        { to: "/mall/content", label: "内容与装修", icon: "shop", permission: "mall:content.manage" },
        { to: "/mall/team", label: "拼团管理", icon: "shop", permission: "mall:team.manage" },
        { to: "/mall/bargain", label: "砍价管理", icon: "shop", permission: "mall:bargain.manage" },
        { to: "/mall/sign", label: "签到管理", icon: "shop", permission: "mall:sign.manage" },
        { to: "/mall/luckdraw", label: "积分抽奖", icon: "shop", permission: "mall:luckdraw.manage" },
        { to: "/mall/marketing", label: "营销奖励配置", icon: "shop", permission: "mall:marketing.config" },
        { to: "/mall/distribution", label: "分销管理", icon: "shop", permission: "mall:distribution.manage" },
        { to: "/mall/fulfillment", label: "履约与自提", icon: "shop", permission: "mall:order.read.all" },
        { to: "/mall/platform", label: "平台配置与任务", icon: "config", permission: "mall:settings.manage" },
      ],
    },
    {
      key: "platform", title: "平台与经营", collapsible: true, defaultOpen: false,
      items: [
        { to: "/reports", label: "运营报表", icon: "chart", permission: "report:read" },
        { to: "/memory", label: "记忆查询", icon: "memory", permission: "monitor:read" },
        { to: "/knowledge", label: "知识库", icon: "book", permission: "rag:manage" },
        { to: "/notices", label: "系统公告", icon: "notice", permission: "notice:manage" },
        { to: "/accounts", label: "人员管理", icon: "users", permission: "account:manage" },
        { to: "/roles", label: "角色权限", icon: "role", permission: "role:manage" },
        { to: "/audit", label: "操作审计", icon: "audit", permission: "audit:read" },
        { to: "/privacy", label: "隐私请求", icon: "privacy", permission: "privacy:manage" },
        { to: "/configs", label: "动态配置", icon: "config", permission: "config:manage" },
        { to: "/tools", label: "工具调试", icon: "tools", permission: "product:read" },
        { to: "/runtime", label: "系统运行态", icon: "runtime", permission: "monitor:read" },
      ],
    },
    { key: "me", title: "个人", items: [{ to: "/profile", label: "个人资料", icon: "profile" }] },
  ], [pendingCount]);

  return (
    <AppShell brand="SaleBot 管理台" sections={sections} permissions={account?.permissions} account={`${account?.display_name ?? ""} · 管理员`} onLogout={() => void logout()}>
      <Outlet />
    </AppShell>
  );
}
