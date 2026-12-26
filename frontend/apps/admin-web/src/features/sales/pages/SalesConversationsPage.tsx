import { ConversationList, type Selection } from "../../../shared/ConversationList";
import { SalesThreadDetail } from "../components/SalesThreadDetail";

export default function SalesConversationsPage() {
  return (
    <ConversationList domainTitle="销售会话">
      {(selection: Selection | null) => selection ? <SalesThreadDetail key={selection.id} selection={selection} /> : null}
    </ConversationList>
  );
}
