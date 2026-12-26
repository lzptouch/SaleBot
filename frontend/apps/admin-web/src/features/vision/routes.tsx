import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const ImageRecordsPage = lazy(() => import("./pages/ImageRecordsPage").then((m) => ({ default: m.ImageRecordsPage })));
const ImageLogsPage = lazy(() => import("./pages/ImageLogsPage").then((m) => ({ default: m.ImageLogsPage })));
const ImageMonitorPage = lazy(() => import("./pages/ImageMonitorPage").then((m) => ({ default: m.ImageMonitorPage })));

export const visionRoutes: RouteObject[] = [
  { path: "image-records", element: <ImageRecordsPage /> },
  { path: "image-logs", element: <ImageLogsPage /> },
  { path: "image-monitor", element: <ImageMonitorPage /> },
];
