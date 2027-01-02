import Taro from "@tarojs/taro";

import { readSession } from "./session";

export function requireLogin(): boolean {
  if (readSession()) return true;
  void Taro.reLaunch({ url: "/pages/login/index" });
  return false;
}
