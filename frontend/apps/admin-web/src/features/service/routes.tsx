import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const AssignmentPage = lazy(() => import("./pages/AssignmentPage").then((m) => ({ default: m.AssignmentPage })));
const TicketsPage = lazy(() => import("./pages/TicketsPage").then((m) => ({ default: m.default })));
const HelpCenterPage = lazy(() => import("./pages/HelpCenterPage").then((m) => ({ default: m.default })));
const CsatPage = lazy(() => import("./pages/CsatPage").then((m) => ({ default: m.CsatPage })));
const MonitorPage = lazy(() => import("./pages/MonitorPage").then((m) => ({ default: m.MonitorPage })));

export const serviceRoutes: RouteObject[] = [
  { path: "assignments", element: <AssignmentPage /> },
  { path: "tickets", element: <TicketsPage /> },
  { path: "help", element: <HelpCenterPage /> },
  { path: "csat", element: <CsatPage /> },
  { path: "monitor", element: <MonitorPage /> },
];
