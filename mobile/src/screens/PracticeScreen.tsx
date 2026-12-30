import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Platform, ScrollView, StyleSheet, Text, View } from 'react-native';
import { EMPTY_TRAINING, keymonkBridge, loadPracticeSentences } from '../bridge';
import type { ActivePromptPayload, KeyboardStatus, TrainingSummary } from '../bridgeContract';
import { PracticeInput } from '../components/PracticeInput';
import { Body, Button, Card, CardTitle } from '../components/ui';
import { colors, radii, spacing } from '../theme';

const ROUND_LENGTH = 8;
/** The keyboard types this for every word while a practice sentence is being recorded. */
const WORD_MARK = '\u2022';

function pickRound(pool: string[]): string[] {
  const copy = [...pool];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy.slice(0, ROUND_LENGTH);
}

interface Round {
  sentences: string[];
  index: number;
  learned: number;
}

export function PracticeScreen({ visible, onTrainingChanged }: { visible: boolean; onTrainingChanged?: () => void }) {
  const [pool, setPool] = useState<string[]>([]);
  const [summary, setSummary] = useState<TrainingSummary>(EMPTY_TRAINING);
  const [status, setStatus] = useState<KeyboardStatus | null>(null);
  const [round, setRound] = useState<Round | null>(null);
  const [wordsDone, setWordsDone] = useState(0);
  const [clearToken, setClearToken] = useState(0);
  const [lastRound, setLastRound] = useState<{ sentences: number; learned: number } | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [tip, setTip] = useState<string | null>(null);
  // Guards against a second "sentence finished" firing while the first is still being saved.
  const busy = useRef(false);
  const marksSeen = useRef(0);

  const refresh = useCallback(async () => {
    try {
      setSummary(await keymonkBridge.getTrainingSummary());
      setStatus(await keymonkBridge.getKeyboardStatus());
    } catch (e) {
      setNote(String((e as Error).message ?? e));
    }
  }, []);

  useEffect(() => {
    loadPracticeSentences().then(setPool);
    refresh();
    return () => {
      keymonkBridge.clearActivePrompt().catch(() => {});
    };
  }, [refresh]);

  const sentence = round ? round.sentences[round.index] : '';
  const words = sentence ? sentence.split(' ') : [];

  const arm = useCallback(async (text: string, index: number) => {
    const payload: ActivePromptPayload = {
      sessionId: 'practice',
      promptId: `practice_${Date.now()}_${index}`,
      prompt: text,
      category: 'practice',
      language: 'en',
      inputMode: 'two_thumb',
      isTutor: false,
      recordIndex: index,
    };
    marksSeen.current = 0;
    setWordsDone(0);
    setClearToken((t) => t + 1);
    await keymonkBridge.setActivePrompt(JSON.stringify(payload));
  }, []);

  const start = async () => {
    if (pool.length === 0) return;
    const sentences = pickRound(pool);
    setLastRound(null);
    setNote(null);
    setTip(null);
    setRound({ sentences, index: 0, learned: 0 });
    await arm(sentences[0], 0);
  };

  const endRound = useCallback(
    async (finished: Round | null) => {
      await keymonkBridge.clearActivePrompt().catch(() => {});
      setRound(null);
      if (finished && finished.index > 0) {
        setLastRound({ sentences: finished.index, learned: finished.learned });
      }
      await refresh();
      onTrainingChanged?.();
    },
    [onTrainingChanged, refresh]
  );

  /** Moves on from the current sentence, keeping it (`ok`) or not (`skipped`). */
  const advance = useCallback(
    async (flag: 'ok' | 'skipped') => {
      if (!round || busy.current) return;
      busy.current = true;
      try {
        const result = await keymonkBridge.finalizePrompt(flag);
        setTip(
          flag === 'ok' && (result.calibrationAdded ?? 0) === 0
            ? 'Nothing was learned from that sentence. Swipe each word as one movement; words tapped a letter at a time cannot be used.'
            : null
        );
        const next: Round = {
          ...round,
          index: round.index + 1,
          learned: round.learned + (result.calibrationAdded ?? 0),
        };
        if (next.index >= round.sentences.length) {
          await endRound(next);
        } else {
          setRound(next);
          await arm(next.sentences[next.index], next.index);
        }
      } catch (e) {
        setNote(String((e as Error).message ?? e));
      } finally {
        busy.current = false;
      }
    },
    [arm, endRound, round]
  );

  const redo = useCallback(async () => {
    if (!round || busy.current) return;
    busy.current = true;
    try {
      await keymonkBridge.finalizePrompt('redo');
      await arm(round.sentences[round.index], round.index);
    } finally {
      busy.current = false;
    }
  }, [arm, round]);

  const onText = (text: string) => {
    if (!round || busy.current) return;
    const marks = text.split(WORD_MARK).length - 1;
    if (marks < marksSeen.current) {
      // Backspace: the recording no longer lines up with the sentence, so start it again.
      redo();
      return;
    }
    marksSeen.current = marks;
    setWordsDone(marks);
    if (marks >= words.length && words.length > 0) advance('ok');
  };

  const apply = async () => {
    try {
      setSummary(await keymonkBridge.applyTraining());
      setNote('Training applied. Try the keyboard; Undo puts back what you had.');
      onTrainingChanged?.();
    } catch (e) {
      Alert.alert('Could not apply training', String((e as Error).message ?? e));
    }
  };

  const undo = async () => {
    try {
      setSummary(await keymonkBridge.undoTraining());
      setNote('Back to what you had before.');
      onTrainingChanged?.();
    } catch (e) {
      Alert.alert('Could not undo', String((e as Error).message ?? e));
    }
  };

  if (round) {
    return (
      <View style={styles.roundRoot} testID="practice-round">
        {/* Leaving the tab puts the keyboard away; coming back restarts the sentence. */}
        {visible ? <PracticeInput clearToken={clearToken} onChangeText={onText} /> : null}
        <View style={styles.progressRow}>
          <Text style={styles.progressText}>
            Sentence {round.index + 1} of {round.sentences.length}
          </Text>
          <View style={styles.progressTrack}>
            <View style={[styles.progressFill, { width: `${(round.index / round.sentences.length) * 100}%` }]} />
          </View>
        </View>

        <View style={styles.sentenceBox}>
          <Text style={styles.sentence} testID="practice-sentence" accessibilityLabel={sentence}>
            {words.map((w, i) => (
              <Text
                key={`${i}-${w}`}
                style={i < wordsDone ? styles.wordDone : i === wordsDone ? styles.wordCurrent : styles.wordTodo}
              >
                {w}
                {i < words.length - 1 ? ' ' : ''}
              </Text>
            ))}
          </Text>
        </View>

        <Text style={styles.hint}>
          Swipe each word in one go, the way you normally would. Nothing you type shows up here: the
          keyboard is only watching where your thumbs land.
        </Text>

        {tip ? <Text style={styles.tip} testID="practice-tip">{tip}</Text> : null}

        {Platform.OS === 'android' && status && !status.selected ? (
          <View style={styles.warning}>
            <Text style={styles.warningText}>DyadKeyboard is not your current keyboard.</Text>
            <Button label="Switch keyboard" onPress={() => keymonkBridge.showKeyboardPicker().then(refresh)} />
          </View>
        ) : null}

        <View style={styles.roundButtons}>
          <Button label="Start over" onPress={redo} style={styles.flex} />
          <Button label="Skip" onPress={() => advance('skipped')} style={styles.flex} />
          <Button label="Done" onPress={() => endRound(round)} style={styles.flex} />
        </View>
      </View>
    );
  }

  const needed = Math.max(0, summary.minMeasurements - summary.measurements);
  const unapplied = summary.measurements - (summary.trained ? summary.appliedMeasurements : 0);

  return (
    <ScrollView contentContainerStyle={styles.scroll} testID="practice-home">
      <Card>
        <CardTitle>Teach the keyboard your thumbs</CardTitle>
        <Body>
          Swipe {ROUND_LENGTH} short sentences. The keyboard learns where your thumbs really land on each
          key, and nothing changes until you apply it.
        </Body>
        {lastRound ? (
          <Text style={styles.good}>
            Round done: {lastRound.sentences} {lastRound.sentences === 1 ? 'sentence' : 'sentences'},{' '}
            {lastRound.learned} key touches learned.
          </Text>
        ) : null}
        <Button
          testID="start-practice"
          label={summary.prompts > 0 ? 'Practice another round' : 'Start practice'}
          tone="primary"
          onPress={start}
          disabled={pool.length === 0}
        />
      </Card>

      <Card>
        <CardTitle>Your training</CardTitle>
        <Body>
          {summary.trained
            ? `The keyboard is using your training (${summary.appliedMeasurements} key touches).`
            : 'The keyboard is using its built-in settings.'}
        </Body>
        <Body muted>
          {summary.prompts === 0
            ? 'No practice yet.'
            : needed > 0
              ? `${summary.measurements} key touches learned. About ${needed} more before it can be applied.`
              : summary.canApply
                ? `${unapplied} new key touches ready to apply.`
                : 'Everything you have practised is applied.'}
        </Body>
        <View style={styles.roundButtons}>
          <Button
            testID="apply-training"
            label="Apply training"
            tone="primary"
            onPress={apply}
            disabled={!summary.canApply}
            style={styles.flex}
          />
          <Button testID="undo-training" label="Undo" onPress={undo} disabled={!summary.canUndo} style={styles.flex} />
        </View>
        {note ? <Text style={styles.note}>{note}</Text> : null}
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: spacing.lg, gap: spacing.lg },
  flex: { flex: 1 },
  roundRoot: { flex: 1, padding: spacing.lg, gap: spacing.lg },
  progressRow: { gap: spacing.sm },
  progressText: { color: colors.textMuted, fontSize: 13, fontWeight: '600' },
  progressTrack: { height: 6, borderRadius: radii.pill, backgroundColor: colors.surfaceElevated, overflow: 'hidden' },
  progressFill: { height: 6, backgroundColor: colors.cyan },
  sentenceBox: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.xl,
    minHeight: 120,
    justifyContent: 'center',
  },
  sentence: { fontSize: 26, lineHeight: 36, fontWeight: '600' },
  wordDone: { color: colors.emerald },
  wordCurrent: { color: colors.textPrimary, textDecorationLine: 'underline', textDecorationColor: colors.cyan },
  wordTodo: { color: colors.textMuted },
  hint: { color: colors.textMuted, fontSize: 14, lineHeight: 20 },
  tip: { color: colors.amber, fontSize: 14, lineHeight: 20 },
  roundButtons: { flexDirection: 'row', gap: spacing.sm },
  warning: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.amber,
    backgroundColor: colors.amberDim,
  },
  warningText: { color: colors.amber, fontSize: 14, fontWeight: '600' },
  good: { color: colors.emerald, fontSize: 15, fontWeight: '600' },
  note: { color: colors.textSecondary, fontSize: 14 },
});
