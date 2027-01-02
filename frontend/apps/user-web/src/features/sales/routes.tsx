import { Navigate } from "react-router-dom";
import type { RouteObject } from "react-router-dom";

export const salesRoutes: RouteObject[] = [
  { path: "sales", element: <Navigate to="/messages?tab=promotion&view=sales" replace /> },
];
