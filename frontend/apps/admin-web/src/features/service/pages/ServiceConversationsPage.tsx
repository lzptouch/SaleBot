import { ConversationList, type Selection } from "../../../shared/ConversationList";
import { ServiceSessionDetail } from "../components/ServiceSessionDetail";

export default function ServiceConversationsPage() {
  return (
    <ConversationList domainTitle="客服会话">
      {(selection: Selection | null) => selection ? <ServiceSessionDetail key={selection.id} selection={selection} /> : null}
    </ConversationList>
  );
}
