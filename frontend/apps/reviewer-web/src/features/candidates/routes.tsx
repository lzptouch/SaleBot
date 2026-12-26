import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const QueuePage = lazy(() => import("./pages/QueuePage").then((m) => ({ default: m.QueuePage })));
const CandidateDetailPage = lazy(() => import("./pages/CandidateDetailPage").then((m) => ({ default: m.CandidateDetailPage })));
const AutoPage = lazy(() => import("./pages/AutoPage").then((m) => ({ default: m.AutoPage })));
const HistoryPage = lazy(() => import("./pages/HistoryPage").then((m) => ({ default: m.HistoryPage })));
const StatsPage = lazy(() => import("./pages/StatsPage").then((m) => ({ default: m.StatsPage })));

export const candidatesRoutes: RouteObject[] = [
  { path: "queue", element: <QueuePage /> },
  { path: "queue/:id", element: <CandidateDetailPage /> },
  { path: "auto", element: <AutoPage /> },
  { path: "history", element: <HistoryPage /> },
  { path: "stats", element: <StatsPage /> },
];
