import { NativeModules } from 'react-native';
import type { KeymonkBridgeNative, PromptBundle, TrainingSummary } from './bridgeContract';

const native: KeymonkBridgeNative | undefined = NativeModules.KeymonkBridge;

export function isNativeBridgeAvailable(): boolean {
  return native != null;
}

/**
 * The native bridge. Every screen runs inside the real app, so a missing bridge is a build
 * problem; calls reject with a clear message rather than pretending to work.
 */
export const keymonkBridge: KeymonkBridgeNative = new Proxy({} as KeymonkBridgeNative, {
  get(_target, method: string) {
    return (...args: unknown[]) => {
      const fn = native?.[method as keyof KeymonkBridgeNative] as
        | ((...a: unknown[]) => Promise<unknown>)
        | undefined;
      if (!fn) return Promise.reject(new Error(`Native bridge unavailable (${method})`));
      return fn(...args);
    };
  },
});

export const EMPTY_TRAINING: TrainingSummary = {
  measurements: 0,
  prompts: 0,
  words: 0,
  activeMs: 0,
  leftTouches: 0,
  rightTouches: 0,
  minMeasurements: 40,
  trained: false,
  appliedMeasurements: 0,
  canApply: false,
  canUndo: false,
  recordCount: 0,
  exportBytes: 0,
  keys: [],
};

const FALLBACK_SENTENCES = [
  'meet me at the north gate before noon',
  'please check the balance on that card',
  'we will bring extra records for the quiet evening',
  'the quick brown fox jumps over the lazy dog',
  'pack my box with five dozen liquor jugs',
  'that was a very good movie last night',
];

/** Lower-case words and apostrophes only: practice is about where thumbs land, not punctuation. */
function simplify(text: string): string {
  return text
    .toLowerCase()
    .replace(/[\u2018\u2019]/g, "'")
    .replace(/[^a-z' ]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Every English practice sentence in the bundle, simplified and de-duplicated. */
export async function loadPracticeSentences(): Promise<string[]> {
  let bundle: PromptBundle = {};
  try {
    bundle = JSON.parse(await keymonkBridge.loadPromptBundle()) as PromptBundle;
  } catch {
    return FALLBACK_SENTENCES;
  }
  const seen = new Set<string>();
  for (const session of [bundle.tutor, ...(bundle.sessions ?? [])]) {
    for (const item of session?.items ?? []) {
      if ((item.language ?? session?.language ?? 'en') !== 'en') continue;
      const text = simplify(item.text);
      const words = text.split(' ').length;
      if (words >= 5 && words <= 12) seen.add(text);
    }
  }
  return seen.size >= 6 ? [...seen] : FALLBACK_SENTENCES;
}
