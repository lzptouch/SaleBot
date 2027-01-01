import type { ReactNode } from "react";
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  View,
  type StyleProp,
  type TextInputProps,
  type ViewStyle,
} from "react-native";

import { colors, radii, spacing } from "./theme";

export function AppButton({
  title,
  onPress,
  loading = false,
  disabled = false,
  variant = "primary",
  accessibilityLabel,
}: {
  title: string;
  onPress: () => void;
  loading?: boolean;
  disabled?: boolean;
  variant?: "primary" | "secondary";
  accessibilityLabel?: string;
}) {
  const blocked = disabled || loading;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel ?? title}
      accessibilityState={{ disabled: blocked, busy: loading }}
      disabled={blocked}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button,
        variant === "secondary" && styles.buttonSecondary,
        pressed && !blocked && (variant === "primary" ? styles.buttonPressed : styles.buttonSecondaryPressed),
        blocked && styles.buttonDisabled,
      ]}
    >
      {loading ? (
        <ActivityIndicator color={variant === "primary" ? colors.white : colors.primary} />
      ) : (
        <Text style={[styles.buttonText, variant === "secondary" && styles.buttonTextSecondary]}>{title}</Text>
      )}
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[styles.card, style]}>{children}</View>;
}

export function SectionTitle({ title }: { title: string }) {
  return <Text style={styles.sectionTitle}>{title}</Text>;
}

export function Badge({
  label,
  tone = "default",
}: {
  label: string;
  tone?: "default" | "primary" | "success" | "warning" | "danger";
}) {
  return (
    <View style={[styles.badge, badgeTones[tone]]}>
      <Text style={[styles.badgeText, badgeTextTones[tone]]}>{label}</Text>
    </View>
  );
}

export function PageHeader({
  title,
  subtitle,
  onBack,
  right,
}: {
  title: string;
  subtitle?: string;
  onBack: () => void;
  right?: ReactNode;
}) {
  return (
    <View style={styles.pageHeader}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="返回"
        hitSlop={10}
        onPress={onBack}
        style={styles.backButton}
      >
        <Text style={styles.backGlyph}>‹</Text>
      </Pressable>
      <View style={styles.pageHeaderText}>
        <Text style={styles.pageHeaderTitle} numberOfLines={1}>{title}</Text>
        {subtitle ? <Text style={styles.pageHeaderSubtitle} numberOfLines={1}>{subtitle}</Text> : null}
      </View>
      {right ?? null}
    </View>
  );
}

export function TextField({
  label,
  hint,
  ...props
}: TextInputProps & { label: string; hint?: string }) {
  return (
    <View style={styles.field}>
      <Text style={styles.fieldLabel}>{label}</Text>
      <TextInput
        accessibilityLabel={label}
        placeholderTextColor="#98A2B3"
        style={[styles.fieldInput, props.multiline && styles.fieldInputMultiline]}
        {...props}
      />
      {hint ? <Text style={styles.fieldHint}>{hint}</Text> : null}
    </View>
  );
}

export function EmptyHint({ children }: { children: ReactNode }) {
  return <Text style={styles.emptyHint}>{children}</Text>;
}

export function ErrorBanner({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <View style={styles.errorBanner} accessibilityRole="alert">
      <Text style={styles.errorText}>{message}</Text>
      {onRetry ? (
        <Pressable accessibilityRole="button" accessibilityLabel="重试" onPress={onRetry} hitSlop={8}>
          <Text style={styles.retryText}>重试</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

export function SuccessBanner({ message }: { message: string }) {
  return (
    <View style={styles.successBanner} accessibilityRole="status">
      <Text style={styles.successText}>{message}</Text>
    </View>
  );
}

export function LoadingView({ message = "加载中…" }: { message?: string }) {
  return (
    <View style={styles.loading}>
      <ActivityIndicator size="large" color={colors.primary} />
      <Text style={styles.loadingText}>{message}</Text>
    </View>
  );
}

export function LoadingScreen({ message = "正在加载…" }: { message?: string }) {
  return (
    <View style={styles.loadingScreen}>
      <View style={styles.brandMark}>
        <Text style={styles.brandMarkText}>S</Text>
      </View>
      <Text style={styles.loadingBrand}>SaleBot</Text>
      <LoadingView message={message} />
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    alignSelf: "flex-start",
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: radii.pill,
  },
  badgeText: {
    fontSize: 11,
    fontWeight: "700",
  },
  pageHeader: {
    minHeight: 56,
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  backButton: {
    width: 36,
    height: 40,
    alignItems: "center",
    justifyContent: "center",
  },
  backGlyph: {
    color: colors.text,
    fontSize: 36,
    lineHeight: 38,
    fontWeight: "300",
  },
  pageHeaderText: {
    flex: 1,
    minWidth: 0,
  },
  pageHeaderTitle: {
    color: colors.text,
    fontSize: 18,
    fontWeight: "800",
  },
  pageHeaderSubtitle: {
    color: colors.muted,
    fontSize: 12,
    marginTop: 2,
  },
  field: {
    gap: spacing.sm,
  },
  fieldLabel: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  fieldInput: {
    minHeight: 48,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    color: colors.text,
    fontSize: 15,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.md,
  },
  fieldInputMultiline: {
    minHeight: 100,
    textAlignVertical: "top",
  },
  fieldHint: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  button: {
    minHeight: 50,
    borderRadius: radii.md,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.lg,
  },
  buttonSecondary: {
    backgroundColor: colors.primarySoft,
  },
  buttonPressed: {
    backgroundColor: colors.primaryPressed,
  },
  buttonSecondaryPressed: {
    backgroundColor: "#E0EAFF",
  },
  buttonDisabled: {
    opacity: 0.55,
  },
  buttonText: {
    color: colors.white,
    fontSize: 16,
    fontWeight: "700",
  },
  buttonTextSecondary: {
    color: colors.primary,
  },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    padding: spacing.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 17,
    fontWeight: "700",
    marginBottom: spacing.md,
  },
  emptyHint: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  errorBanner: {
    borderRadius: radii.sm,
    backgroundColor: colors.dangerSoft,
    padding: spacing.md,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  successBanner: {
    borderRadius: radii.sm,
    backgroundColor: colors.successSoft,
    padding: spacing.md,
  },
  successText: {
    color: colors.success,
    fontSize: 13,
    lineHeight: 20,
  },
  errorText: {
    color: colors.danger,
    fontSize: 14,
    lineHeight: 20,
    flex: 1,
  },
  retryText: {
    color: colors.danger,
    fontWeight: "700",
    fontSize: 14,
  },
  loading: {
    alignItems: "center",
    justifyContent: "center",
    gap: spacing.md,
    paddingVertical: spacing.xxl,
  },
  loadingText: {
    color: colors.muted,
    fontSize: 14,
  },
  loadingScreen: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.background,
    gap: spacing.sm,
  },
  brandMark: {
    width: 54,
    height: 54,
    borderRadius: 18,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  brandMarkText: {
    color: colors.white,
    fontSize: 28,
    fontWeight: "800",
  },
  loadingBrand: {
    color: colors.text,
    fontSize: 20,
    fontWeight: "800",
  },
});

const badgeTones = StyleSheet.create({
  default: { backgroundColor: colors.subtle },
  primary: { backgroundColor: colors.primarySoft },
  success: { backgroundColor: colors.successSoft },
  warning: { backgroundColor: "#FFFAEB" },
  danger: { backgroundColor: colors.dangerSoft },
});

const badgeTextTones = StyleSheet.create({
  default: { color: colors.muted },
  primary: { color: colors.primary },
  success: { color: colors.success },
  warning: { color: "#B54708" },
  danger: { color: colors.danger },
});
