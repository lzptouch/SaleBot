import { Platform } from "react-native";
import * as ImagePicker from "expo-image-picker";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";

import type { ChatImageAsset } from "./types";

export async function pickChatImage(source: "library" | "camera"): Promise<ChatImageAsset | null> {
  if (source === "camera" && Platform.OS === "web") {
    throw new Error("当前预览环境不支持拍照，请从相册选择图片。");
  }
  if (source === "camera") {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) throw new Error("需要相机权限才能拍照，请到系统设置中开启。");
  } else if (Platform.OS !== "web") {
    const permission = await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permission.granted) throw new Error("需要相册权限才能选择图片，请到系统设置中开启。");
  }

  const options: ImagePicker.ImagePickerOptions = {
    mediaTypes: ["images"],
    allowsEditing: false,
    quality: 1,
  };
  const result = source === "camera"
    ? await ImagePicker.launchCameraAsync(options)
    : await ImagePicker.launchImageLibraryAsync(options);
  if (result.canceled || !result.assets?.length) return null;

  const asset = result.assets[0];
  if (!asset?.uri) throw new Error("没有读取到图片，请重新选择。");
  // 相机常见 HEIC，服务端聊天上传只接受 PNG/JPEG/WebP/GIF；
  // 统一降采样并重新编码为 JPEG，同时去掉原图 EXIF。
  const context = ImageManipulator.manipulate(asset.uri, { maxWidth: 1600, maxHeight: 1600 });
  const image = await context.renderAsync();
  const saved = await image.saveAsync({ compress: 0.82, format: SaveFormat.JPEG });
  return {
    uri: saved.uri,
    name: `chat-${Date.now()}.jpg`,
    type: "image/jpeg",
  };
}
