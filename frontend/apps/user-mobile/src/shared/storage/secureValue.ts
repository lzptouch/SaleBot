import * as SecureStore from "expo-secure-store";
import { Platform } from "react-native";

const isWebPreview = Platform.OS === "web";

export async function readSecureValue(key: string): Promise<string | null> {
  if (isWebPreview) {
    if (typeof window === "undefined" || !window.localStorage) return null;
    return window.localStorage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

export async function writeSecureValue(key: string, value: string): Promise<void> {
  if (isWebPreview) {
    if (typeof window !== "undefined") window.localStorage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

export async function removeSecureValue(key: string): Promise<void> {
  if (isWebPreview) {
    if (typeof window !== "undefined") window.localStorage.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}
