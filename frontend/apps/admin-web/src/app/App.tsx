import { Route, Routes } from "react-router-dom";
import { LoginPage, MfaPage, RequireRole } from "@salebot/auth";
import AdminLayout from "./AdminLayout";
import AdminRouter from "./router";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage title="SaleBot 管理员登录" />} />
      <Route path="/mfa" element={<MfaPage />} />
      <Route element={<RequireRole roles={["admin"]}><AdminLayout /></RequireRole>}>
        <Route path="/*" element={<AdminRouter />} />
      </Route>
    </Routes>
  );
}
