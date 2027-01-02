import { getAddresses } from "./api";

/** 拼团/砍价订单要求实物商品带收货地址时使用默认地址；没有地址时明确提示。 */
export async function resolveDefaultAddressId(): Promise<string> {
  const data = await getAddresses();
  const address = (data.items || []).find((item) => item.is_default) || data.items?.[0];
  if (!address) {
    throw new Error("请先添加收货地址：可在普通商品结算页新增地址后再参加拼团或砍价");
  }
  return address.id;
}
