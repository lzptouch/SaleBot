import { Platform } from "react-native";

export type UploadAsset = {
  uri: string;
  name: string;
  type: string;
};

/**
 * 构建聊天图片上传表单。原生端 FormData 接受 { uri, name, type }；
 * Web 预览先取出 Blob 再 append。页面层不直接调用 fetch/FormData。
 */
export async function buildUploadForm(
  asset: UploadAsset,
  fields: Record<string, string | undefined> = {},
): Promise<FormData> {
  const form = new FormData();
  if (Platform.OS === "web") {
    const response = await fetch(asset.uri);
    const blob = await response.blob();
    form.append("file", blob, asset.name);
  } else {
    form.append("file", asset as unknown as Blob);
  }
  for (const [key, value] of Object.entries(fields)) {
    if (value !== undefined) form.append(key, value);
  }
  return form;
}
