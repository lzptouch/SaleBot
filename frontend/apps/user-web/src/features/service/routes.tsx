import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const ServicePage = lazy(() => import("./pages/ServicePage"));

export const serviceRoutes: RouteObject[] = [
  { path: "service", element: <ServicePage /> },
];
