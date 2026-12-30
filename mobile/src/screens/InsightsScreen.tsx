import React, { useEffect, useState } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { EMPTY_TRAINING, keymonkBridge } from '../bridge';
import type { KeyOffset, TrainingSummary } from '../bridgeContract';
import { Body, Card, CardTitle, Stat } from '../components/ui';
import { colors, radii, spacing } from '../theme';

const ROWS = ['qwertyuiop', 'asdfghjkl', 'zxcvbnm'];
const LEFT_HAND = new Set('qwertasdfgzxcvb');
/** Fewer touches than this on a key is too little to say anything about it. */
const MIN_TOUCHES = 3;

function describe(k: KeyOffset): string {
  const parts: string[] = [];
  const pct = (v: number) => `${Math.round(Math.abs(v) * 100)}%`;
  if (Math.abs(k.dx) >= 0.08) parts.push(`${pct(k.dx)} of a key to the ${k.dx > 0 ? 'right' : 'left'}`);
  if (Math.abs(k.dy) >= 0.08) parts.push(`${pct(k.dy)} of a key ${k.dy > 0 ? 'low' : 'high'}`);
  return parts.join(' and ');
}

function KeyMap({ keys }: { keys: KeyOffset[] }) {
  const byKey = new Map(keys.map((k) => [k.key, k]));
  return (
    <View style={styles.map} testID="aim-map">
      {ROWS.map((row) => (
        <View key={row} style={styles.mapRow}>
          {row.split('').map((ch) => {
            const k = byKey.get(ch);
            const known = !!k && k.n >= MIN_TOUCHES;
            // Half a key either way is the edge of the key.
            const left = 50 + Math.max(-0.5, Math.min(0.5, k?.dx ?? 0)) * 100;
            const top = 50 + Math.max(-0.5, Math.min(0.5, k?.dy ?? 0)) * 100;
            return (
              <View key={ch} style={[styles.mapKey, !known && styles.mapKeyUnknown]}>
                <Text style={styles.mapLetter}>{ch}</Text>
                {known ? (
                  <View
                    style={[
                      styles.mapDot,
                      { left: `${left}%`, top: `${top}%`, backgroundColor: LEFT_HAND.has(ch) ? colors.cyan : colors.amber },
                    ]}
                  />
                ) : null}
              </View>
            );
          })}
        </View>
      ))}
    </View>
  );
}

export function InsightsScreen({ refreshKey }: { refreshKey: number }) {
  const [summary, setSummary] = useState<TrainingSummary>(EMPTY_TRAINING);

  useEffect(() => {
    keymonkBridge.getTrainingSummary().then(setSummary).catch(() => {});
  }, [refreshKey]);

  if (summary.prompts === 0) {
    return (
      <ScrollView contentContainerStyle={styles.scroll} testID="insights-empty">
        <Card>
          <CardTitle>Nothing to show yet</CardTitle>
          <Body>Do a practice round and this page will show how you type: your speed, how you split work between thumbs, and where you land on each key.</Body>
        </Card>
      </ScrollView>
    );
  }

  const minutes = summary.activeMs / 60000;
  const wpm = minutes > 0 ? Math.round(summary.words / minutes) : 0;
  const touches = summary.leftTouches + summary.rightTouches;
  const leftShare = touches > 0 ? summary.leftTouches / touches : 0.5;

  const known = summary.keys.filter((k) => k.n >= MIN_TOUCHES);
  const strongest = [...known]
    .filter((k) => k.n >= 5 && describe(k) !== '')
    .sort((a, b) => Math.hypot(b.dx, b.dy) - Math.hypot(a.dx, a.dy))
    .slice(0, 3);

  const mean = (side: 'left' | 'right', axis: 'dx' | 'dy') => {
    const ks = known.filter((k) => LEFT_HAND.has(k.key) === (side === 'left'));
    const n = ks.reduce((s, k) => s + k.n, 0);
    return n > 0 ? ks.reduce((s, k) => s + k[axis] * k.n, 0) / n : 0;
  };
  const drift = (side: 'left' | 'right') => {
    const text = describe({ key: '', n: 1, dx: mean(side, 'dx'), dy: mean(side, 'dy') });
    return text === '' ? 'lands close to the middle of its keys' : `tends to land ${text}`;
  };

  return (
    <ScrollView contentContainerStyle={styles.scroll} testID="insights">
      <Card>
        <View style={styles.statRow}>
          <Stat value={String(wpm)} label="words / min" />
          <Stat value={String(summary.words)} label="words" />
          <Stat value={String(summary.prompts)} label="sentences" />
        </View>
        <Body muted>Measured over your practice sentences only.</Body>
      </Card>

      <Card>
        <CardTitle>Thumb balance</CardTitle>
        <View style={styles.balanceTrack}>
          <View style={[styles.balanceLeft, { flex: Math.max(0.02, leftShare) }]} />
          <View style={[styles.balanceRight, { flex: Math.max(0.02, 1 - leftShare) }]} />
        </View>
        <View style={styles.balanceLabels}>
          <Text style={[styles.balanceLabel, { color: colors.cyan }]}>Left {Math.round(leftShare * 100)}%</Text>
          <Text style={[styles.balanceLabel, { color: colors.amber }]}>Right {Math.round((1 - leftShare) * 100)}%</Text>
        </View>
        <Body muted>Share of touches that start on each half of the keyboard.</Body>
      </Card>

      <Card>
        <CardTitle>Where you land</CardTitle>
        <KeyMap keys={summary.keys} />
        <Body muted>
          Each dot is where your thumb lands on that key on average. The middle of the key is a dead-centre hit.
          Faded keys have not come up enough yet.
        </Body>
        <Body>Your left thumb {drift('left')}.</Body>
        <Body>Your right thumb {drift('right')}.</Body>
        {strongest.length > 0 ? (
          <View style={styles.callouts}>
            <Text style={styles.calloutHead}>Furthest off centre</Text>
            {strongest.map((k) => (
              <Text key={k.key} style={styles.callout}>
                <Text style={styles.calloutKey}>{k.key.toUpperCase()}</Text>  {describe(k)}
              </Text>
            ))}
          </View>
        ) : null}
      </Card>

      <Card>
        <CardTitle>What the keyboard is using</CardTitle>
        <Body>
          {summary.trained
            ? `Your training, from ${summary.appliedMeasurements} key touches.`
            : 'Its built-in settings. Apply your training on the Practice tab to use what is shown here.'}
        </Body>
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  scroll: { padding: spacing.lg, gap: spacing.lg },
  statRow: { flexDirection: 'row' },
  balanceTrack: { flexDirection: 'row', height: 14, borderRadius: radii.pill, overflow: 'hidden', gap: 2 },
  balanceLeft: { backgroundColor: colors.cyan },
  balanceRight: { backgroundColor: colors.amber },
  balanceLabels: { flexDirection: 'row', justifyContent: 'space-between' },
  balanceLabel: { fontSize: 14, fontWeight: '700' },
  map: { gap: 5, alignItems: 'center' },
  mapRow: { flexDirection: 'row', gap: 4 },
  mapKey: {
    width: 29,
    height: 40,
    borderRadius: radii.sm,
    backgroundColor: colors.surfaceElevated,
    borderWidth: 1,
    borderColor: colors.borderBright,
    alignItems: 'center',
    justifyContent: 'center',
  },
  mapKeyUnknown: { opacity: 0.35 },
  mapLetter: { position: 'absolute', top: 2, left: 4, color: colors.textMuted, fontSize: 10, fontWeight: '700' },
  mapDot: { position: 'absolute', width: 8, height: 8, borderRadius: 4, marginLeft: -4, marginTop: -4 },
  callouts: { gap: 4 },
  calloutHead: { color: colors.textMuted, fontSize: 12, fontWeight: '700', textTransform: 'uppercase', letterSpacing: 0.6 },
  callout: { color: colors.textSecondary, fontSize: 15 },
  calloutKey: { color: colors.textPrimary, fontWeight: '800' },
});
