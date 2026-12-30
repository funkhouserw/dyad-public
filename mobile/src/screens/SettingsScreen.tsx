import React, { useCallback, useEffect, useState } from 'react';
import { Alert, AppState, Linking, Modal, Platform, ScrollView, StyleSheet, Switch, Text, TextInput, View } from 'react-native';
import { EMPTY_TRAINING, keymonkBridge } from '../bridge';
import type { HandednessMode, KeyboardStatus, LearnedWords, TrainingSummary, TypingPrefs } from '../bridgeContract';
import { Body, Button, Card, CardTitle, Segmented } from '../components/ui';
import { colors, formatBytes, radii, spacing } from '../theme';

const HEIGHT_MIN = 180;
const HEIGHT_MAX = 340;
const HEIGHT_STEP = 12;
const PRIVACY_URL = 'https://corporateshill.com/dyadkeyboard/privacy';
const TERMS_URL = 'https://corporateshill.com/dyadkeyboard/terms';
/** Last line of a learned-words export; must match `LearnedWordsExport.footer` in the iOS keyboard. */
const EXPORT_FOOTER = '# end of learned words';

interface Shortcut {
  trigger: string;
  expansion: string;
}

/** The keyboard stores shortcuts as one `trigger<TAB>expansion` per line. */
function parseShortcuts(tsv: string): Shortcut[] {
  return tsv
    .split('\n')
    .map((line) => line.split('\t'))
    .filter((parts) => parts.length >= 2 && parts[0].trim() !== '' && !parts[0].startsWith('#'))
    .map((parts) => ({ trigger: parts[0].trim(), expansion: parts.slice(1).join(' ').trim() }));
}

function serializeShortcuts(list: Shortcut[]): string {
  return list
    .filter((s) => s.trigger.trim() !== '' && s.expansion.trim() !== '')
    .map((s) => `${s.trigger.trim().replace(/\s+/g, '')}\t${s.expansion.trim().replace(/[\t\n]+/g, ' ')}`)
    .join('\n');
}

function ToggleRow({ label, value, onChange }: { label: string; value: boolean; onChange: (v: boolean) => void }) {
  return (
    <View style={styles.toggleRow}>
      <Text style={styles.rowLabel}>{label}</Text>
      <Switch
        accessibilityLabel={label}
        value={value}
        onValueChange={onChange}
        trackColor={{ true: colors.cyan, false: colors.borderBright }}
      />
    </View>
  );
}

export function SettingsScreen({ refreshKey, onTrainingChanged }: { refreshKey: number; onTrainingChanged: () => void }) {
  const [status, setStatus] = useState<KeyboardStatus | null>(null);
  const [delay, setDelay] = useState(20);
  const [hand, setHand] = useState<HandednessMode>('left');
  const [prefs, setPrefs] = useState<TypingPrefs>({
    hapticsEnabled: true,
    autoCapEnabled: true,
    doubleSpacePeriod: true,
    keyboardHeightDp: 236,
  });
  const [training, setTraining] = useState<TrainingSummary>(EMPTY_TRAINING);
  const [shorthand, setShorthand] = useState('');
  const [shortcuts, setShortcuts] = useState<Shortcut[]>([]);
  const [shortcutsDirty, setShortcutsDirty] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [learned, setLearned] = useState<LearnedWords>({ enabled: true, count: 0, countKnown: false });
  // iOS only: the marker the export field holds while waiting for the keyboard to type the words out.
  const [exportMarker, setExportMarker] = useState<string | null>(null);

  const guard = useCallback(async (work: () => Promise<void>) => {
    try {
      await work();
      setError(null);
    } catch (e) {
      setError(String((e as Error).message ?? e));
    }
  }, []);

  const loadStatus = useCallback(
    () =>
      guard(async () => {
        setStatus(await keymonkBridge.getKeyboardStatus());
        setTraining(await keymonkBridge.getTrainingSummary());
        setLearned(await keymonkBridge.getLearnedWords());
      }),
    [guard]
  );

  useEffect(() => {
    guard(async () => {
      setDelay(await keymonkBridge.getAutoCommitDelayMs());
      setHand(await keymonkBridge.getHandedness());
      setPrefs(await keymonkBridge.getTypingPrefs());
      const cfg = await keymonkBridge.readShorthandConfig();
      setShorthand(cfg.shorthand);
      setShortcuts(parseShortcuts(cfg.expansions));
    });
  }, [guard]);

  // The user leaves the app to turn the keyboard on, so check again whenever they come back.
  useEffect(() => {
    loadStatus();
    const sub = AppState.addEventListener('change', (state) => {
      if (state === 'active') loadStatus();
    });
    return () => sub.remove();
  }, [loadStatus, refreshKey]);

  const changePrefs = (next: TypingPrefs) => {
    setPrefs(next);
    guard(() =>
      keymonkBridge.setTypingPrefs(next.hapticsEnabled, next.autoCapEnabled, next.doubleSpacePeriod, next.keyboardHeightDp)
    );
  };

  const changeHeight = (by: number) => {
    const keyboardHeightDp = Math.max(HEIGHT_MIN, Math.min(HEIGHT_MAX, prefs.keyboardHeightDp + by));
    changePrefs({ ...prefs, keyboardHeightDp });
  };

  const editShortcut = (index: number, patch: Partial<Shortcut>) => {
    setShortcuts((list) => list.map((s, i) => (i === index ? { ...s, ...patch } : s)));
    setShortcutsDirty(true);
  };

  const saveShortcuts = () =>
    guard(async () => {
      await keymonkBridge.saveShorthandConfig(shorthand, serializeShortcuts(shortcuts));
      setShortcuts((list) => list.filter((s) => s.trigger.trim() !== '' && s.expansion.trim() !== ''));
      setShortcutsDirty(false);
    });

  const confirmForgetWords = () => {
    Alert.alert(
      'Forget learned words?',
      'The keyboard forgets every word it has learned from your typing. Suggestions go back to how they were when you installed it. It cannot be undone.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Forget',
          style: 'destructive',
          onPress: () => guard(async () => setLearned(await keymonkBridge.forgetLearnedWords())),
        },
      ]
    );
  };

  const exportWords = () =>
    guard(async () => {
      if (Platform.OS === 'ios') {
        setExportMarker(await keymonkBridge.beginLearnedWordsExport());
      } else {
        await keymonkBridge.exportLearnedWords();
      }
    });

  const closeExport = () => {
    setExportMarker(null);
    guard(() => keymonkBridge.endLearnedWordsExport());
  };

  /** The keyboard replaces the marker with the learned words, ending with a fixed last line. */
  const onExportText = (text: string) => {
    if (!text.includes(EXPORT_FOOTER)) return;
    setExportMarker(null);
    guard(async () => {
      await keymonkBridge.endLearnedWordsExport();
      // The share sheet cannot be presented until the export sheet has finished closing.
      await new Promise((resolve) => setTimeout(resolve, 700));
      await keymonkBridge.shareLearnedWords(text.trimStart());
    });
  };

  const confirmReset = () => {
    Alert.alert(
      'Delete all training?',
      'This forgets everything the keyboard learned from practice and deletes the stored practice sentences. It cannot be undone.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Delete',
          style: 'destructive',
          onPress: () =>
            guard(async () => {
              setTraining(await keymonkBridge.resetTraining());
              onTrainingChanged();
            }),
        },
      ]
    );
  };

  const ios = Platform.OS === 'ios';
  const ready = ios ? status?.enabled : status?.enabled && status?.selected;

  return (
    <ScrollView
      contentContainerStyle={styles.scroll}
      automaticallyAdjustKeyboardInsets
      keyboardDismissMode="interactive"
      keyboardShouldPersistTaps="handled"
      testID="settings"
    >
      {error ? <Text style={styles.error}>{error}</Text> : null}

      <Card>
        <CardTitle>{ready ? 'Keyboard is set up' : 'Turn on the keyboard'}</CardTitle>
        {ready ? (
          <Body>
            {ios
              ? 'Hold the globe key on any keyboard and choose DyadKeyboard to switch to it.'
              : 'DyadKeyboard is your current keyboard.'}
          </Body>
        ) : ios ? (
          <>
            <Body>1. Open Settings, then Keyboards.</Body>
            <Body>2. Turn on DyadKeyboard. It does not need Full Access.</Body>
            <Body>3. In any app, hold the globe key and choose DyadKeyboard.</Body>
          </>
        ) : (
          <>
            <Body>1. Turn on DyadKeyboard in the system keyboard list.</Body>
            <Body>2. Choose it as your current keyboard.</Body>
          </>
        )}
        <View style={styles.buttonRow}>
          <Button
            label={ios ? 'Open Settings' : 'Keyboard list'}
            tone={ready ? 'neutral' : 'primary'}
            onPress={() => guard(() => keymonkBridge.openKeyboardSettings())}
            style={styles.flex}
          />
          {!ios ? (
            <Button
              label="Choose keyboard"
              tone={status?.enabled && !status.selected ? 'primary' : 'neutral'}
              onPress={() => guard(() => keymonkBridge.showKeyboardPicker())}
              style={styles.flex}
            />
          ) : null}
        </View>
      </Card>

      <Card>
        <CardTitle>Typing</CardTitle>
        <Text style={styles.rowLabel}>Finish a swiped word</Text>
        <Segmented
          options={[
            { label: '20 ms', value: 20 },
            { label: '60 ms', value: 60 },
            { label: '80 ms', value: 80 },
            { label: 'On space', value: -1 },
          ]}
          value={delay}
          onChange={(v) => {
            setDelay(v);
            guard(() => keymonkBridge.setAutoCommitDelayMs(v));
          }}
        />
        <Body muted>How long after your thumbs lift before the word is entered. Shorter feels faster.</Body>

        <Text style={styles.rowLabel}>Starting point for your thumbs</Text>
        <Segmented
          options={[
            { label: 'Lean left', value: 'left' as HandednessMode },
            { label: 'Neutral', value: 'neutral' as HandednessMode },
            { label: 'Lean right', value: 'right' as HandednessMode },
          ]}
          value={hand}
          onChange={(v) => {
            setHand(v);
            guard(() => keymonkBridge.setHandedness(v));
          }}
        />
        <Body muted>
          {training.trained
            ? 'Not in use right now: the keyboard is using your applied training instead.'
            : 'A rough guess at where your thumbs land, used until you apply your own training.'}
        </Body>

        <ToggleRow label="Vibrate on key press" value={prefs.hapticsEnabled} onChange={(v) => changePrefs({ ...prefs, hapticsEnabled: v })} />
        <ToggleRow label="Capitalise sentences" value={prefs.autoCapEnabled} onChange={(v) => changePrefs({ ...prefs, autoCapEnabled: v })} />
        <ToggleRow label="Double space for a full stop" value={prefs.doubleSpacePeriod} onChange={(v) => changePrefs({ ...prefs, doubleSpacePeriod: v })} />

        <View style={styles.toggleRow}>
          <Text style={styles.rowLabel}>Keyboard height</Text>
          <View style={styles.stepper}>
            <Button label="−" onPress={() => changeHeight(-HEIGHT_STEP)} disabled={prefs.keyboardHeightDp <= HEIGHT_MIN} style={styles.stepButton} />
            <Text style={styles.stepValue}>{prefs.keyboardHeightDp}</Text>
            <Button label="+" onPress={() => changeHeight(HEIGHT_STEP)} disabled={prefs.keyboardHeightDp >= HEIGHT_MAX} style={styles.stepButton} />
          </View>
        </View>
      </Card>

      <Card>
        <CardTitle>Text shortcuts</CardTitle>
        <Body muted>Type the short form and the keyboard offers the full text.</Body>
        {shortcuts.map((s, i) => (
          <View key={i} style={styles.shortcutRow}>
            <TextInput
              style={[styles.input, styles.triggerInput]}
              value={s.trigger}
              onChangeText={(t) => editShortcut(i, { trigger: t })}
              placeholder="omw"
              placeholderTextColor={colors.textMuted}
              autoCapitalize="none"
              autoCorrect={false}
            />
            <TextInput
              style={[styles.input, styles.flex]}
              value={s.expansion}
              onChangeText={(t) => editShortcut(i, { expansion: t })}
              placeholder="on my way"
              placeholderTextColor={colors.textMuted}
              autoCapitalize="none"
            />
            <Button
              label="×"
              onPress={() => {
                setShortcuts((list) => list.filter((_, j) => j !== i));
                setShortcutsDirty(true);
              }}
              style={styles.stepButton}
            />
          </View>
        ))}
        <View style={styles.buttonRow}>
          <Button
            label="Add shortcut"
            onPress={() => setShortcuts((list) => [...list, { trigger: '', expansion: '' }])}
            style={styles.flex}
          />
          <Button label="Save" tone="primary" onPress={saveShortcuts} disabled={!shortcutsDirty} style={styles.flex} />
        </View>
      </Card>

      <Card>
        <CardTitle>Your training data</CardTitle>
        <Body>
          {training.recordCount === 0
            ? 'No practice sentences stored yet.'
            : `${training.recordCount} practice ${training.recordCount === 1 ? 'sentence' : 'sentences'} stored on this device (${formatBytes(training.exportBytes)}).`}
        </Body>
        <Body muted>
          Practice data comes only from sentences in the Practice tab, never from typing in other apps. It stays on
          this device unless you export it.
        </Body>
        <View style={styles.buttonRow}>
          <Button
            testID="export-training"
            label="Export"
            onPress={() => guard(() => keymonkBridge.exportTrainingData())}
            disabled={training.recordCount === 0}
            style={styles.flex}
          />
          <Button
            label="Delete all"
            tone="danger"
            onPress={confirmReset}
            disabled={training.prompts === 0 && training.recordCount === 0 && !training.trained}
            style={styles.flex}
          />
        </View>
      </Card>

      <Card>
        <CardTitle>Learned words</CardTitle>
        <ToggleRow
          label="Learn the words I use"
          value={learned.enabled}
          onChange={(v) => {
            setLearned({ ...learned, enabled: v });
            guard(async () => setLearned(await keymonkBridge.setLearnWords(v)));
          }}
        />
        <Body muted>
          The keyboard counts the words you enter, and the word before each, so its suggestions fit how you write.
          It skips password, email and web address fields. The counts stay on this device.
        </Body>
        {learned.countKnown ? (
          <Body>
            {learned.count === 0
              ? 'No words learned yet.'
              : `${learned.count} ${learned.count === 1 ? 'word' : 'words'} learned.`}
          </Body>
        ) : null}
        <View style={styles.buttonRow}>
          <Button
            testID="export-words"
            label="Export"
            onPress={exportWords}
            disabled={learned.countKnown && learned.count === 0}
            style={styles.flex}
          />
          <Button
            testID="forget-words"
            label="Forget all"
            tone="danger"
            onPress={confirmForgetWords}
            disabled={learned.countKnown && learned.count === 0}
            style={styles.flex}
          />
        </View>
      </Card>

      <Modal visible={exportMarker !== null} animationType="slide" transparent onRequestClose={closeExport}>
        <View style={styles.modalBackdrop}>
          <View style={styles.modalSheet}>
            <CardTitle>Export learned words</CardTitle>
            <Body>
              Your learned words are kept inside the keyboard, where this app cannot read them. Switch to
              DyadKeyboard now: hold the globe key and choose DyadKeyboard. It will hand the words over and the
              share sheet will open.
            </Body>
            {exportMarker !== null ? (
              <TextInput
                testID="export-words-field"
                style={styles.exportField}
                defaultValue={exportMarker}
                onChangeText={onExportText}
                autoFocus
                multiline
                autoCorrect={false}
                autoCapitalize="none"
                spellCheck={false}
              />
            ) : null}
            <Button label="Cancel" onPress={closeExport} />
          </View>
        </View>
      </Modal>

      <Text style={styles.footer}>DyadKeyboard is free software under the GNU AGPL v3. It has no network access.</Text>
      <View style={styles.links}>
        <Text style={styles.link} accessibilityRole="link" onPress={() => Linking.openURL(PRIVACY_URL)}>
          Privacy policy
        </Text>
        <Text style={styles.link} accessibilityRole="link" onPress={() => Linking.openURL(TERMS_URL)}>
          Terms of use
        </Text>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: spacing.lg, gap: spacing.lg, paddingBottom: spacing.xxl * 2 },
  flex: { flex: 1 },
  error: { color: colors.rose, fontSize: 14 },
  buttonRow: { flexDirection: 'row', gap: spacing.sm },
  rowLabel: { color: colors.textPrimary, fontSize: 15, fontWeight: '600', flexShrink: 1 },
  toggleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: 44, gap: spacing.md },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  stepButton: { minWidth: 46, paddingHorizontal: 0 },
  stepValue: { color: colors.textPrimary, fontSize: 16, fontWeight: '700', minWidth: 40, textAlign: 'center' },
  shortcutRow: { flexDirection: 'row', gap: spacing.sm, alignItems: 'center' },
  input: {
    minHeight: 46,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.borderBright,
    backgroundColor: colors.surfaceMuted,
    color: colors.textPrimary,
    paddingHorizontal: spacing.md,
    fontSize: 15,
  },
  triggerInput: { width: 86 },
  modalBackdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.6)', justifyContent: 'flex-start', paddingTop: 80, padding: spacing.lg },
  modalSheet: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  exportField: { height: 1, opacity: 0, padding: 0 },
  links: { flexDirection: 'row', justifyContent: 'center', gap: spacing.lg },
  link: { color: colors.cyan, fontSize: 13, fontWeight: '600' },
  footer: { color: colors.textMuted, fontSize: 12, textAlign: 'center' },
});
