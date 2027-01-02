import { Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Spinner } from "@salebot/ui";
import { salesRoutes } from "../features/sales/routes";
import { serviceRoutes } from "../features/service/routes";
import { messagesRoutes } from "../features/messages/routes";
import { ticketsRoutes } from "../features/tickets/routes";
import { helpRoutes } from "../features/help/routes";
import { profileRoutes } from "../features/profile/routes";
import { mallRoutes } from "../features/mall/routes";

const allRoutes = [...messagesRoutes, ...salesRoutes, ...serviceRoutes, ...ticketsRoutes, ...helpRoutes, ...profileRoutes, ...mallRoutes];

export default function UserRouter() {
  return (
    <Suspense fallback={<Spinner label="正在加载页面…" />}>
      <Routes>
        <Route index element={<Navigate to="/mall" replace />} />
        {allRoutes.map((r) => <Route key={r.path} path={r.path} element={r.element} />)}
        <Route path="*" element={<Navigate to="/mall" replace />} />
      </Routes>
    </Suspense>
  );
}
