import type { MallAddress } from "@salebot/types";

import { apiClient } from "../../shared/auth/authClient";

/** 实物拼团/砍价订单没有单独地址选择页时，沿用账号默认地址（其次第一条地址）。 */
export async function resolveDefaultAddressId(): Promise<string> {
  const data = await apiClient.get<{ items: MallAddress[] }>("/api/v1/mall/addresses");
  const items = data.items ?? [];
  const address = items.find((item) => item.is_default) ?? items[0];
  if (!address) {
    throw new Error("实物商品活动需要收货地址，请先在「收货地址」中新增地址");
  }
  return address.id;
}
