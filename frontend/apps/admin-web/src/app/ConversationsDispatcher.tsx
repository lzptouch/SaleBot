import { useSearchParams } from "react-router-dom";
import ServiceConversationsPage from "../features/service/pages/ServiceConversationsPage";
import SalesConversationsPage from "../features/sales/pages/SalesConversationsPage";

/** 会话中心按 ?domain=service|sales 分派到对应业务域页面，保持 URL 向后兼容。 */
export default function ConversationsDispatcher() {
  const [params] = useSearchParams();
  return params.get("domain") === "sales" ? <SalesConversationsPage /> : <ServiceConversationsPage />;
}
