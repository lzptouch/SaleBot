import type { ImageSourcePropType } from "react-native";

import { resolveApiUrl } from "./auth/authClient";

// Seed 商品图来自 Web 端 public/mall 的 SVG；原生端预渲染为 PNG 后随 App 打包。
const LOCAL_MALL_IMAGES: Record<string, ImageSourcePropType> = {
  "/mall/keyboard.svg": require("../../assets/mall/keyboard.png"),
  "/mall/mug.svg": require("../../assets/mall/mug.png"),
  "/mall/saas-pro.svg": require("../../assets/mall/saas-pro.png"),
  "/mall/saas-std.svg": require("../../assets/mall/saas-std.png"),
  "/mall/banner-keyboard.svg": require("../../assets/mall/banner-keyboard.png"),
  "/mall/banner-sale.svg": require("../../assets/mall/banner-sale.png"),
  "/mall/banner-service.svg": require("../../assets/mall/banner-service.png"),
};

export function productImageSource(url?: string | null): ImageSourcePropType | null {
  if (!url) return null;
  let key = url.split(/[?#]/)[0];
  if (/^https?:\/\//i.test(url)) {
    try {
      key = new URL(url).pathname;
    } catch {
      // 非标准 URL 使用原值走远端回退。
    }
  }
  const local = LOCAL_MALL_IMAGES[key];
  return local ?? { uri: resolveApiUrl(url) };
}

export const bannerImageSource = productImageSource;
