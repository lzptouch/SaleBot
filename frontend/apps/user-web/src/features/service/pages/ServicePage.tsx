import ServiceConversation from "../../../shared/conversations/ServiceConversation";

/**
 * `/service` 路由薄壳：客服会话主体已抽到 `ServiceConversation` 组件，
 * 消息中心页面复用同一组件，两处行为一致。
 */
export default function ServicePage() {
  return <ServiceConversation />;
}
