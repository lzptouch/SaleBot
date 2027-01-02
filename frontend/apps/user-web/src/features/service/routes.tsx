import { Navigate } from "react-router-dom";
import type { RouteObject } from "react-router-dom";

export const serviceRoutes: RouteObject[] = [
  { path: "service", element: <Navigate to="/messages?tab=service" replace /> },
];
