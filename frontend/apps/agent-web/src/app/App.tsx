import { Route, Routes } from "react-router-dom";
import { LoginPage, MfaPage, RequireRole } from "@salebot/auth";
import AgentLayout from "../layouts/AgentLayout";
import AgentRouter from "./router";

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage title="SaleBot 客服端" />} />
      <Route path="/mfa" element={<MfaPage />} />
      <Route element={<RequireRole roles={["agent"]}><AgentLayout /></RequireRole>}>
        <Route path="/*" element={<AgentRouter />} />
      </Route>
    </Routes>
  );
}
