import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const MessagesPage = lazy(() => import("./pages/MessagesPage"));

export const messagesRoutes: RouteObject[] = [
  { path: "messages", element: <MessagesPage /> },
];
