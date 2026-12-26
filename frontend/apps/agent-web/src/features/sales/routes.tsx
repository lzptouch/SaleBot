import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const PerformancePage = lazy(() => import("./pages/PerformancePage"));

export const salesRoutes: RouteObject[] = [
  { path: "performance", element: <PerformancePage /> },
];
