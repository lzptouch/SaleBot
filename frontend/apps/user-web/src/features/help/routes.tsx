import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const HelpPage = lazy(() => import("./pages/HelpPage"));

export const helpRoutes: RouteObject[] = [
  { path: "help", element: <HelpPage /> },
];
