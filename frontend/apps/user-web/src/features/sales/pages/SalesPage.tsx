import SalesConversation from "../../../shared/conversations/SalesConversation";

/**
 * `/sales` 路由薄壳：销售会话主体已抽到 `SalesConversation` 组件，
 * 消息中心页面复用同一组件，两处行为一致。
 */
export default function SalesPage() {
  return <SalesConversation />;
}
