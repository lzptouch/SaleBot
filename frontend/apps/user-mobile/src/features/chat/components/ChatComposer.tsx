import { ActivityIndicator, Image, Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { colors, radii, spacing } from "../../../shared/ui/theme";

type ChatComposerProps = {
  value: string;
  onChangeText: (value: string) => void;
  onSend: () => void;
  onStop?: () => void;
  canSend: boolean;
  sending?: boolean;
  generating?: boolean;
  imageUri?: string | null;
  imageBusy?: boolean;
  onPickImage?: (source: "library" | "camera") => void;
  onRemoveImage?: () => void;
  placeholder: string;
};

export function ChatComposer({
  value,
  onChangeText,
  onSend,
  onStop,
  canSend,
  sending = false,
  generating = false,
  imageUri,
  imageBusy = false,
  onPickImage,
  onRemoveImage,
  placeholder,
}: ChatComposerProps) {
  const blocked = sending || generating || imageBusy;
  return (
    <View style={styles.composer}>
      {imageUri ? (
        <View style={styles.previewRow}>
          <Image accessibilityLabel="待发送图片" source={{ uri: imageUri }} style={styles.preview} resizeMode="cover" />
          <View style={styles.previewMeta}>
            <Text style={styles.previewTitle}>图片已准备发送</Text>
            <Text style={styles.previewHint}>可同时填写文字说明</Text>
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="移除图片"
            disabled={sending}
            hitSlop={8}
            onPress={onRemoveImage}
          >
            <Text style={styles.removeText}>移除</Text>
          </Pressable>
        </View>
      ) : null}

      <TextInput
        accessibilityLabel="消息输入框"
        editable={!sending}
        maxLength={2000}
        multiline
        onChangeText={onChangeText}
        placeholder={placeholder}
        placeholderTextColor="#98A2B3"
        style={styles.input}
        value={value}
      />

      <View style={styles.actionRow}>
        {onPickImage ? (
          <>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="从相册选择图片"
              disabled={blocked}
              onPress={() => onPickImage("library")}
              style={styles.attachButton}
            >
              <Text style={styles.attachText}>相册</Text>
            </Pressable>
            {Platform.OS !== "web" ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="拍照"
                disabled={blocked}
                onPress={() => onPickImage("camera")}
                style={styles.attachButton}
              >
                <Text style={styles.attachText}>拍照</Text>
              </Pressable>
            ) : null}
          </>
        ) : null}
        <View style={styles.spacer} />
        {generating && onStop ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="停止生成"
            onPress={onStop}
            style={styles.stopButton}
          >
            <Text style={styles.stopText}>停止</Text>
          </Pressable>
        ) : null}
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="发送"
          accessibilityState={{ disabled: !canSend || blocked }}
          disabled={!canSend || blocked}
          onPress={onSend}
          style={[styles.sendButton, (!canSend || blocked) && styles.sendButtonDisabled]}
        >
          {sending ? (
            <ActivityIndicator size="small" color={colors.white} />
          ) : (
            <Text style={styles.sendText}>{imageBusy ? "处理中" : "发送"}</Text>
          )}
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  composer: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.sm,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  previewRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.sm,
  },
  preview: {
    width: 48,
    height: 48,
    borderRadius: radii.sm,
    backgroundColor: colors.subtle,
  },
  previewMeta: {
    flex: 1,
    gap: 2,
  },
  previewTitle: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
  },
  previewHint: {
    color: colors.muted,
    fontSize: 11,
  },
  removeText: {
    color: colors.danger,
    fontSize: 13,
    fontWeight: "600",
  },
  input: {
    minHeight: 46,
    maxHeight: 124,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    color: colors.text,
    fontSize: 15,
    lineHeight: 22,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
  },
  actionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  spacer: {
    flex: 1,
  },
  attachButton: {
    paddingHorizontal: 8,
    paddingVertical: 6,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  attachText: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
  },
  stopButton: {
    paddingHorizontal: 12,
    paddingVertical: 8,
    borderRadius: radii.sm,
    backgroundColor: colors.dangerSoft,
  },
  stopText: {
    color: colors.danger,
    fontSize: 13,
    fontWeight: "700",
  },
  sendButton: {
    minWidth: 66,
    minHeight: 38,
    paddingHorizontal: 18,
    borderRadius: radii.pill,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  sendButtonDisabled: {
    opacity: 0.45,
  },
  sendText: {
    color: colors.white,
    fontSize: 14,
    fontWeight: "700",
  },
});
