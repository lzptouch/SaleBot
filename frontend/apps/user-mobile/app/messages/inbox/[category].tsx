import { Redirect, useLocalSearchParams } from "expo-router";

import { InboxScreen } from "../../../src/features/messages/InboxScreen";

export default function InboxRoute() {
  const params = useLocalSearchParams<{ category?: string | string[] }>();
  const raw = Array.isArray(params.category) ? params.category[0] : params.category;
  if (raw !== "system" && raw !== "promotion") return <Redirect href="/messages" />;
  return <InboxScreen category={raw} />;
}
