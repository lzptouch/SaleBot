import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const AccountsPage = lazy(() => import("./pages/AccountsPage").then((m) => ({ default: m.default })));
const RolesPage = lazy(() => import("./pages/RolesPage").then((m) => ({ default: m.default })));
const MemoryPage = lazy(() => import("./pages/MemoryPage").then((m) => ({ default: m.MemoryPage })));
const NoticesPage = lazy(() => import("./pages/NoticesPage").then((m) => ({ default: m.NoticesPage })));
const KnowledgePage = lazy(() => import("./pages/KnowledgePage").then((m) => ({ default: m.KnowledgePage })));
const AuditPage = lazy(() => import("./pages/AuditPage").then((m) => ({ default: m.AuditPage })));
const PrivacyPage = lazy(() => import("./pages/PrivacyPage").then((m) => ({ default: m.PrivacyPage })));
const ConfigsPage = lazy(() => import("./pages/ConfigsPage").then((m) => ({ default: m.ConfigsPage })));
const ReportsPage = lazy(() => import("./pages/ReportsPage").then((m) => ({ default: m.ReportsPage })));
const ToolsPage = lazy(() => import("./pages/ToolsPage").then((m) => ({ default: m.ToolsPage })));
const RuntimePage = lazy(() => import("./pages/RuntimePage").then((m) => ({ default: m.RuntimePage })));

export const platformRoutes: RouteObject[] = [
  { path: "accounts", element: <AccountsPage /> },
  { path: "roles", element: <RolesPage /> },
  { path: "memory", element: <MemoryPage /> },
  { path: "notices", element: <NoticesPage /> },
  { path: "knowledge", element: <KnowledgePage /> },
  { path: "audit", element: <AuditPage /> },
  { path: "privacy", element: <PrivacyPage /> },
  { path: "configs", element: <ConfigsPage /> },
  { path: "reports", element: <ReportsPage /> },
  { path: "tools", element: <ToolsPage /> },
  { path: "runtime", element: <RuntimePage /> },
];
