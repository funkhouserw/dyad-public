/**
 * Shared contract between the React Native app (`mobile/src/`) and the native bridges:
 * `KeymonkBridgeModule.kt` on Android and `KeymonkBridge.swift` (exported by `KeymonkBridge.m`)
 * on iOS. Keep method names and payload shapes aligned with this file on both platforms.
 */

export type PromptFlag = 'ok' | 'skipped' | 'redo';

export type HandednessMode = 'left' | 'right' | 'neutral';

/** The keyboard's memory of words the user has entered, used to rank suggestions. */
export interface LearnedWords {
  enabled: boolean;
  /** Distinct words learned. Only meaningful when `countKnown` is true. */
  count: number;
  /** False on iOS, where the words live in the keyboard's own storage and the app cannot count them. */
  countKnown: boolean;
}

export interface TypingPrefs {
  hapticsEnabled: boolean;
  autoCapEnabled: boolean;
  doubleSpacePeriod: boolean;
  keyboardHeightDp: number;
}

export interface KeyboardStatus {
  /** The keyboard is turned on in the system settings. */
  enabled: boolean;
  /** Android: it is the current keyboard. iOS: it has been shown at least once, if known. */
  selected: boolean;
}

/** The sentence the keyboard should record touches for. */
export interface ActivePromptPayload {
  sessionId: string;
  promptId: string;
  prompt: string;
  category: string;
  language: string;
  inputMode: 'two_thumb';
  isTutor: false;
  recordIndex: number;
}

export interface FinalizePromptResult {
  saved: boolean;
  eventCount: number;
  path: string;
  /** Key touches this sentence added to what has been learned. */
  calibrationAdded?: number;
}

/** Where the user's touches land on one key, averaged over practice. */
export interface KeyOffset {
  key: string;
  n: number;
  /** Mean offset from the key centre in key widths (positive = right). */
  dx: number;
  /** Mean offset from the key centre in key heights (positive = down). */
  dy: number;
}

export interface TrainingSummary {
  /** Key touches learned from practice so far. */
  measurements: number;
  /** Practice sentences completed. */
  prompts: number;
  words: number;
  /** Time spent typing practice sentences, first touch to last. */
  activeMs: number;
  leftTouches: number;
  rightTouches: number;
  /** Key touches needed before training can be applied. */
  minMeasurements: number;
  /** The keyboard is using applied training rather than a built-in preset. */
  trained: boolean;
  appliedMeasurements: number;
  /** There is practice that has not been applied yet, and enough of it. */
  canApply: boolean;
  canUndo: boolean;
  /** Practice sentences stored on the device and included in an export. */
  recordCount: number;
  exportBytes: number;
  keys: KeyOffset[];
}

export interface ShorthandConfig {
  shorthand: string;
  expansions: string;
  paramsVersion: number;
}

export interface SaveShorthandResult {
  paramsVersion: number;
}

export interface KeymonkBridgeNative {
  getKeyboardStatus(): Promise<KeyboardStatus>;
  openKeyboardSettings(): Promise<void>;
  /** Android only; resolves without doing anything on iOS. */
  showKeyboardPicker(): Promise<void>;

  loadPromptBundle(): Promise<string>;
  setActivePrompt(payloadJson: string): Promise<void>;
  clearActivePrompt(): Promise<void>;
  finalizePrompt(flag: PromptFlag): Promise<FinalizePromptResult>;

  getTrainingSummary(): Promise<TrainingSummary>;
  /** Puts what was learned from practice into use. */
  applyTraining(): Promise<TrainingSummary>;
  /** Restores what was in use before the last apply. */
  undoTraining(): Promise<TrainingSummary>;
  /** Forgets everything learned and deletes the stored practice sentences. */
  resetTraining(): Promise<TrainingSummary>;
  /** Opens the system share sheet with the stored practice sentences. */
  exportTrainingData(): Promise<void>;

  getLearnedWords(): Promise<LearnedWords>;
  setLearnWords(enabled: boolean): Promise<LearnedWords>;
  forgetLearnedWords(): Promise<LearnedWords>;
  /** Android: opens the share sheet with the learned words. */
  exportLearnedWords(): Promise<void>;
  /** iOS: starts an export and returns the marker the export field must hold for the keyboard to answer. */
  beginLearnedWordsExport(): Promise<string>;
  /** iOS: cancels or finishes an export request. */
  endLearnedWordsExport(): Promise<void>;
  /** iOS: opens the share sheet with the text the keyboard typed into the export field. */
  shareLearnedWords(text: string): Promise<void>;

  getAutoCommitDelayMs(): Promise<number>;
  setAutoCommitDelayMs(delayMs: number): Promise<void>;
  getHandedness(): Promise<HandednessMode>;
  setHandedness(mode: HandednessMode): Promise<void>;
  getTypingPrefs(): Promise<TypingPrefs>;
  setTypingPrefs(
    hapticsEnabled: boolean,
    autoCapEnabled: boolean,
    doubleSpacePeriod: boolean,
    keyboardHeightDp: number
  ): Promise<void>;

  readShorthandConfig(): Promise<ShorthandConfig>;
  saveShorthandConfig(shorthand: string, expansions: string): Promise<SaveShorthandResult>;
}

/** Prompt bundle produced by `eval/prompt_generator.py`. Only the fields the app reads. */
export interface PromptItem {
  id?: string;
  text: string;
  category: string;
  language?: string;
}

export interface PromptSession {
  session_id: string;
  language?: string;
  items: PromptItem[];
}

export interface PromptBundle {
  tutor?: PromptSession;
  sessions?: PromptSession[];
}
