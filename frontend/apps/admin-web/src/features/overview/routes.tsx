import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const DashboardPage = lazy(() => import("./pages/DashboardPage").then((m) => ({ default: m.default })));

export const overviewRoutes: RouteObject[] = [
  { path: "dashboard", element: <DashboardPage /> },
];
