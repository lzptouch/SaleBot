import { lazy } from "react";
import type { RouteObject } from "react-router-dom";

const ProfilePage = lazy(() => import("./pages/ProfilePage").then((m) => ({ default: m.default })));

export const profileRoutes: RouteObject[] = [
  { path: "profile", element: <ProfilePage /> },
];
