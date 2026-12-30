import { StatusBar } from 'expo-status-bar';
import React, { useCallback, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, useSafeAreaInsets } from 'react-native-safe-area-context';
import { isNativeBridgeAvailable } from './src/bridge';
import { InsightsScreen } from './src/screens/InsightsScreen';
import { PracticeScreen } from './src/screens/PracticeScreen';
import { SettingsScreen } from './src/screens/SettingsScreen';
import { colors, spacing } from './src/theme';

type TabKey = 'practice' | 'insights' | 'settings';

const TABS: { key: TabKey; label: string }[] = [
  { key: 'practice', label: 'Practice' },
  { key: 'insights', label: 'Insights' },
  { key: 'settings', label: 'Settings' },
];

export default function App() {
  return (
    <SafeAreaProvider>
      <Shell />
    </SafeAreaProvider>
  );
}

function Shell() {
  const insets = useSafeAreaInsets();
  const [tab, setTab] = useState<TabKey>('practice');
  // Bumped whenever training changes, so the other tabs reload what they show.
  const [trainingVersion, setTrainingVersion] = useState(0);
  const onTrainingChanged = useCallback(() => setTrainingVersion((v) => v + 1), []);

  return (
    <View style={[styles.safeArea, { paddingTop: insets.top }]}>
      <StatusBar style="light" />
      <View style={styles.header}>
        <View style={[styles.dot, { backgroundColor: colors.cyan }]} />
        <View style={[styles.dot, { backgroundColor: colors.amber }]} />
        <Text style={styles.title}>DyadKeyboard</Text>
      </View>

      {!isNativeBridgeAvailable() ? (
        <Text style={styles.banner}>This build is missing its native module, so nothing here will work.</Text>
      ) : null}

      <View style={styles.body}>
        {/* Practice stays mounted so a round in progress survives a look at another tab. */}
        <View style={[styles.screen, tab !== 'practice' && styles.hidden]}>
          <PracticeScreen visible={tab === 'practice'} onTrainingChanged={onTrainingChanged} />
        </View>
        {tab === 'insights' ? <InsightsScreen refreshKey={trainingVersion} /> : null}
        {tab === 'settings' ? <SettingsScreen refreshKey={trainingVersion} onTrainingChanged={onTrainingChanged} /> : null}
      </View>

      <View style={[styles.tabBar, { paddingBottom: insets.bottom }]}>
        {TABS.map((t) => {
          const selected = t.key === tab;
          return (
            <Pressable
              key={t.key}
              testID={`tab-${t.key}`}
              accessibilityRole="tab"
              accessibilityLabel={t.label}
              accessibilityState={{ selected }}
              onPress={() => setTab(t.key)}
              style={styles.tab}
            >
              <View style={[styles.tabMark, selected && { backgroundColor: colors.cyan }]} />
              <Text style={[styles.tabLabel, selected && { color: colors.cyan }]}>{t.label}</Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: colors.bg },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 6,
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.md,
    paddingBottom: spacing.md,
  },
  dot: { width: 9, height: 9, borderRadius: 5 },
  title: { color: colors.textPrimary, fontSize: 20, fontWeight: '800', marginLeft: 4 },
  banner: { color: colors.rose, paddingHorizontal: spacing.lg, paddingBottom: spacing.sm, fontSize: 14 },
  body: { flex: 1 },
  screen: { flex: 1 },
  hidden: { display: 'none' },
  tabBar: {
    flexDirection: 'row',
    borderTopWidth: 1,
    borderTopColor: colors.border,
    backgroundColor: colors.surface,
  },
  tab: { flex: 1, alignItems: 'center', paddingBottom: spacing.md, gap: spacing.sm },
  tabMark: { height: 3, alignSelf: 'stretch', backgroundColor: 'transparent' },
  tabLabel: { color: colors.textMuted, fontSize: 14, fontWeight: '700' },
});
