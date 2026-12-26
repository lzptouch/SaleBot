import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const CandidatesPage = lazy(() => import("./pages/CandidatesPage").then((m) => ({ default: m.default })));
const EvalPage = lazy(() => import("./pages/EvalPage").then((m) => ({ default: m.EvalPage })));
const CompliancePage = lazy(() => import("./pages/CompliancePage").then((m) => ({ default: m.CompliancePage })));

export const salesRoutes: RouteObject[] = [
  { path: "candidates", element: <CandidatesPage /> },
  { path: "eval", element: <EvalPage /> },
  { path: "compliance", element: <CompliancePage /> },
];
