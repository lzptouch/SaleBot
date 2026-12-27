import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const CandidatesPage = lazy(() => import("./pages/CandidatesPage").then((m) => ({ default: m.default })));
const EvalPage = lazy(() => import("./pages/EvalPage").then((m) => ({ default: m.EvalPage })));
const CompliancePage = lazy(() => import("./pages/CompliancePage").then((m) => ({ default: m.CompliancePage })));
const SalesPipelinePage = lazy(() => import("./pages/SalesPipelinePage").then((m) => ({ default: m.SalesPipelinePage })));

export const salesRoutes: RouteObject[] = [
  { path: "candidates", element: <CandidatesPage /> },
  { path: "eval", element: <EvalPage /> },
  { path: "compliance", element: <CompliancePage /> },
  { path: "pipeline", element: <SalesPipelinePage /> },
];
