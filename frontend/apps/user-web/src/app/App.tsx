import { Route, Routes } from "react-router-dom";
import { LoginPage, MfaPage, RequireRole } from "@salebot/auth";
import UserLayout from "../layouts/UserLayout";
import UserRouter from "./router";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage title="SaleBot 用户端" />} />
      <Route path="/mfa" element={<MfaPage />} />
      <Route element={<RequireRole roles={["user"]}><UserLayout /></RequireRole>}>
        <Route path="/*" element={<UserRouter />} />
      </Route>
    </Routes>
  );
}
