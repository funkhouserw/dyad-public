import React from 'react';
import {
  Platform,
  requireNativeComponent,
  StyleSheet,
  TextInput,
  type NativeSyntheticEvent,
  type ViewStyle,
} from 'react-native';

interface Props {
  /** Bump to empty the field. */
  clearToken: number;
  onChangeText: (text: string) => void;
}

interface NativeProps {
  style?: ViewStyle;
  wantsKeyboard: boolean;
  clearToken: number;
  onPracticeText: (e: NativeSyntheticEvent<{ text: string }>) => void;
}

const NativePracticeInput =
  Platform.OS === 'ios' ? requireNativeComponent<NativeProps>('DyadPracticeInput') : null;

/**
 * The invisible text field the practice keyboard types into.
 *
 * Android: an ordinary field; DyadKeyboard has to be the current keyboard.
 * iOS: a native field that runs DyadKeyboard inside the app, so it works whichever keyboard is
 * selected system-wide (see mobile/ios/DyadKeyboard/PracticeInput.swift).
 */
export function PracticeInput({ clearToken, onChangeText }: Props) {
  if (NativePracticeInput) {
    return (
      <NativePracticeInput
        style={styles.hidden}
        wantsKeyboard
        clearToken={clearToken}
        onPracticeText={(e) => onChangeText(e.nativeEvent.text)}
      />
    );
  }
  return (
    <TextInput
      key={clearToken}
      style={styles.hidden}
      autoFocus
      autoCapitalize="none"
      autoCorrect={false}
      caretHidden
      contextMenuHidden
      importantForAutofill="no"
      onChangeText={onChangeText}
    />
  );
}

const styles = StyleSheet.create({
  hidden: { position: 'absolute', width: 1, height: 1, opacity: 0 },
});
