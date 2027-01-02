import Taro from "@tarojs/taro";

import { request } from "./api/clients";
import type { MallOrder, PaymentResult, WechatPayParams } from "./api/types";

type PayResponse = {
  order: MallOrder;
  pay_params?: WechatPayParams;
  pending?: boolean;
  idempotent?: boolean;
};

/**
 * 发起当前订单的小程序微信支付。
 *
 * wx.requestPayment 的 success 仅表示客户端交互结束，最终是否支付成功必须调用
 * 服务端主动查询接口；取消/失败时也查询一次，防止“客户端取消但支付已成功”的竞态。
 */
export async function payOrderWithWechat(orderId: string): Promise<PaymentResult> {
  const pay = await request<PayResponse>(
    `/api/v1/miniapp/orders/${encodeURIComponent(orderId)}/pay`,
    { method: "POST" },
  );
  if (pay.order.status === "paid" || pay.order.status === "completed") {
    return { paid: true };
  }
  let cancelled = false;
  const params = pay.pay_params;
  if (params) {
    try {
      await Taro.requestPayment({
        timeStamp: params.timeStamp,
        nonceStr: params.nonceStr,
        package: params.package,
        signType: params.signType,
        paySign: params.paySign,
      });
    } catch {
      cancelled = true;
    }
  }
  const synced = await request<{ paid: boolean; trade_state?: string }>(
    `/api/v1/miniapp/orders/${encodeURIComponent(orderId)}/pay/sync`,
    { method: "POST" },
  );
  return { paid: synced.paid, cancelled, tradeState: synced.trade_state };
}
