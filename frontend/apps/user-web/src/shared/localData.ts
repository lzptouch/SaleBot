import { deleteDraftsByPrefix, listDraftKeys, sweepDrafts } from "./draft";

export const BUY_NOW_KEY = "mall:buy-now";

function accountDraftPrefix(accountId?: string): string {
  return accountId ? `user:${accountId}:` : "";
}

export function accountDraftKey(accountId: string, domain: "sales" | "service", resourceId: string): string {
  return `user:${accountId}:${domain}:${resourceId}`;
}

export function readBuyNow(): string | null {
  if (typeof sessionStorage === "undefined") return null;
  return sessionStorage.getItem(BUY_NOW_KEY);
}

export function clearBuyNow(): void {
  if (typeof sessionStorage !== "undefined") sessionStorage.removeItem(BUY_NOW_KEY);
}

export async function getLocalDataSummary(accountId?: string) {
  const draftCount = accountId ? (await listDraftKeys(accountDraftPrefix(accountId))).length : 0;
  return { draftCount, buyNow: Boolean(readBuyNow()) };
}

/** 清理当前账号在本机保存的草稿与立即购买临时意图；其他账号的命名空间不受影响。 */
export async function clearLocalUserData(accountId?: string): Promise<void> {
  if (accountId) {
    await deleteDraftsByPrefix(accountDraftPrefix(accountId));
  }
  await sweepDrafts();
  clearBuyNow();
}

export async function pruneExpiredLocalData(): Promise<void> {
  await sweepDrafts();
}
