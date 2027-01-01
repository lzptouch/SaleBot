import { Pressable, StyleSheet, Text, View } from "react-native";

import { colors, radii, spacing } from "../../../shared/ui/theme";

export function QuantityStepper({
  value,
  min = 1,
  max,
  onChange,
  disabled = false,
}: {
  value: number;
  min?: number;
  max?: number;
  onChange: (next: number) => void;
  disabled?: boolean;
}) {
  const upper = max ?? 999;
  return (
    <View style={styles.stepper}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="减少数量"
        disabled={disabled || value <= min}
        hitSlop={4}
        onPress={() => onChange(Math.max(min, value - 1))}
        style={[styles.button, (disabled || value <= min) && styles.disabled]}
      >
        <Text style={styles.buttonText}>−</Text>
      </Pressable>
      <Text style={styles.value} accessibilityLabel={`数量 ${value}`}>{value}</Text>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="增加数量"
        disabled={disabled || value >= upper}
        hitSlop={4}
        onPress={() => onChange(Math.min(upper, value + 1))}
        style={[styles.button, (disabled || value >= upper) && styles.disabled]}
      >
        <Text style={styles.buttonText}>＋</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  stepper: {
    flexDirection: "row",
    alignItems: "center",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
    overflow: "hidden",
  },
  button: {
    width: 32,
    height: 32,
    alignItems: "center",
    justifyContent: "center",
  },
  disabled: {
    opacity: 0.35,
  },
  buttonText: {
    color: colors.text,
    fontSize: 18,
    fontWeight: "600",
    lineHeight: 20,
  },
  value: {
    minWidth: 28,
    textAlign: "center",
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
});
