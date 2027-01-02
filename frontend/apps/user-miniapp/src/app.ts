import { useLaunch } from "@tarojs/taro";
import type { PropsWithChildren } from "react";

import "./app.scss";

function App({ children }: PropsWithChildren) {
  useLaunch(() => {
    // 隐私同意与登录恢复由页面入口按需处理，不在这里静默请求用户信息。
  });
  return children;
}

export default App;
