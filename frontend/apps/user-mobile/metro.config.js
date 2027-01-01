const path = require("node:path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);

// 手机端是独立依赖树（Expo 需要 React 19，Web 工作区仍为 React 18）。
// 共享类型包通过 file: 软链引入，需加入 Metro 观察目录。
config.watchFolders = [
  ...(config.watchFolders ?? []),
  path.resolve(__dirname, "../../packages/types"),
];

module.exports = config;
