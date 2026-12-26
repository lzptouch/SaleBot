import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const InboxPage = lazy(() => import("./pages/InboxPage"));
const QueuePage = lazy(() => import("./pages/QueuePage"));
const TicketsPage = lazy(() => import("./pages/TicketsPage"));

export const serviceRoutes: RouteObject[] = [
  { path: "inbox", element: <InboxPage /> },
  { path: "queue", element: <QueuePage /> },
  { path: "tickets", element: <TicketsPage /> },
];
