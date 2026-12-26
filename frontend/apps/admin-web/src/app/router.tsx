import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Spinner } from "@salebot/ui";
import { overviewRoutes } from "../features/overview/routes";
import { serviceRoutes } from "../features/service/routes";
import { salesRoutes } from "../features/sales/routes";
import { visionRoutes } from "../features/vision/routes";
import { platformRoutes } from "../features/platform/routes";
import { profileRoutes } from "../features/profile/routes";
import { mallRoutes } from "../features/mall/routes";

const ConversationsDispatcher = lazy(() => import("./ConversationsDispatcher"));
const allRoutes = [...overviewRoutes, ...serviceRoutes, ...salesRoutes, ...visionRoutes, ...platformRoutes, ...profileRoutes, ...mallRoutes];

export default function AdminRouter() {
  return (
    <Suspense fallback={<Spinner label="正在加载页面…" />}>
      <Routes>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/conversations" element={<ConversationsDispatcher />} />
        {allRoutes.map((route) => <Route key={route.path} path={route.path} element={route.element} />)}
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Routes>
    </Suspense>
  );
}
