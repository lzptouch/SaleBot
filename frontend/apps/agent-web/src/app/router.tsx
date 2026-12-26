import { Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { Spinner } from "@salebot/ui";
import { serviceRoutes } from "../features/service/routes";
import { salesRoutes } from "../features/sales/routes";
import { profileRoutes } from "../features/profile/routes";

const allRoutes = [...serviceRoutes, ...salesRoutes, ...profileRoutes];

export default function AgentRouter() {
  return (
    <Suspense fallback={<Spinner label="正在加载页面…" />}>
      <Routes>
        <Route index element={<Navigate to="/inbox" replace />} />
        {allRoutes.map((r) => <Route key={r.path} path={r.path} element={r.element} />)}
        <Route path="*" element={<Navigate to="/inbox" replace />} />
      </Routes>
    </Suspense>
  );
}
