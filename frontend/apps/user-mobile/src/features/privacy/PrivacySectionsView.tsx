import { StyleSheet, Text, View } from "react-native";

import { colors, spacing } from "../../shared/ui/theme";
import { PRIVACY_SECTIONS } from "./policyContent";

export function PrivacySectionsView() {
  return (
    <View style={styles.container}>
      {PRIVACY_SECTIONS.map((section) => (
        <View key={section.title} style={styles.section}>
          <Text style={styles.title}>{section.title}</Text>
          {(section.paragraphs ?? []).map((paragraph, index) => (
            <Text key={`${section.title}-p-${index}`} style={styles.paragraph}>
              {paragraph}
            </Text>
          ))}
          {(section.bullets ?? []).map((bullet, index) => (
            <View key={`${section.title}-b-${index}`} style={styles.bulletRow}>
              <Text style={styles.bulletDot}>•</Text>
              <Text style={styles.bulletText}>{bullet}</Text>
            </View>
          ))}
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  container: { gap: spacing.lg },
  section: { gap: spacing.sm },
  title: { color: colors.text, fontSize: 15, fontWeight: "800", lineHeight: 22 },
  paragraph: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  bulletRow: { flexDirection: "row", gap: spacing.sm, alignItems: "flex-start" },
  bulletDot: { color: colors.primary, fontSize: 14, lineHeight: 21, fontWeight: "800" },
  bulletText: { color: colors.muted, fontSize: 13, lineHeight: 21, flex: 1 },
});
