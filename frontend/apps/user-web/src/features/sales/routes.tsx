import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const SalesPage = lazy(() => import("./pages/SalesPage"));

export const salesRoutes: RouteObject[] = [
  { path: "sales", element: <SalesPage /> },
];
