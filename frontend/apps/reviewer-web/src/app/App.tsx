import { Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { LoginPage, MfaPage, RequireRole } from "@salebot/auth";
import { Spinner } from "@salebot/ui";
import ReviewerLayout from "../layouts/ReviewerLayout";
import { candidatesRoutes } from "../features/candidates/routes";
import { profileRoutes } from "../features/profile/routes";

const allRoutes = [...candidatesRoutes, ...profileRoutes];

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage title="SaleBot 审核员登录" />} />
      <Route path="/mfa" element={<MfaPage />} />
      <Route element={<RequireRole roles={["reviewer"]}><ReviewerLayout /></RequireRole>}>
        <Route path="/*" element={
          <Suspense fallback={<Spinner label="正在加载页面…" />}>
            <Routes>
              <Route index element={<Navigate to="/queue" replace />} />
              {allRoutes.map((r) => <Route key={r.path} path={r.path} element={r.element} />)}
              <Route path="*" element={<Navigate to="/queue" replace />} />
            </Routes>
          </Suspense>
        } />
      </Route>
    </Routes>
  );
}
