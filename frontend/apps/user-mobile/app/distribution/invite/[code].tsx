import { useLocalSearchParams } from "expo-router";

import { DistributionScreen } from "../../../src/features/distribution/DistributionScreen";

export default function DistributionInviteRoute() {
  const params = useLocalSearchParams<{ code?: string | string[] }>();
  const code = Array.isArray(params.code) ? params.code[0] : params.code ?? "";
  return <DistributionScreen initialInviteCode={code} />;
}
