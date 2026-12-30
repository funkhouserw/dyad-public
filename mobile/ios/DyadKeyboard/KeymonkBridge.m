// Exposes the Swift KeymonkBridge class and the practice text field to React Native. Method names
// and argument order must match mobile/src/bridgeContract.ts and the Android KeymonkBridgeModule.

#import <React/RCTBridgeModule.h>
#import <React/RCTViewManager.h>

#define KM_PROMISE resolver:(RCTPromiseResolveBlock)resolve rejecter:(RCTPromiseRejectBlock)reject
#define KM_NOARG(name) RCT_EXTERN_METHOD(name:(RCTPromiseResolveBlock)resolve rejecter:(RCTPromiseRejectBlock)reject)

@interface RCT_EXTERN_MODULE(KeymonkBridge, NSObject)

KM_NOARG(getKeyboardStatus)
KM_NOARG(openKeyboardSettings)
KM_NOARG(showKeyboardPicker)
KM_NOARG(loadPromptBundle)
RCT_EXTERN_METHOD(setActivePrompt:(NSString *)payloadJson KM_PROMISE)
KM_NOARG(clearActivePrompt)
RCT_EXTERN_METHOD(finalizePrompt:(NSString *)flag KM_PROMISE)
KM_NOARG(getTrainingSummary)
KM_NOARG(applyTraining)
KM_NOARG(undoTraining)
KM_NOARG(resetTraining)
KM_NOARG(exportTrainingData)
KM_NOARG(getAutoCommitDelayMs)
RCT_EXTERN_METHOD(setAutoCommitDelayMs:(nonnull NSNumber *)delayMs KM_PROMISE)
KM_NOARG(getHandedness)
RCT_EXTERN_METHOD(setHandedness:(NSString *)mode KM_PROMISE)
KM_NOARG(getLearnedWords)
RCT_EXTERN_METHOD(setLearnWords:(BOOL)enabled
                  resolver:(RCTPromiseResolveBlock)resolve
                  rejecter:(RCTPromiseRejectBlock)reject)
KM_NOARG(forgetLearnedWords)
KM_NOARG(beginLearnedWordsExport)
KM_NOARG(endLearnedWordsExport)
RCT_EXTERN_METHOD(shareLearnedWords:(NSString *)text
                  resolver:(RCTPromiseResolveBlock)resolve
                  rejecter:(RCTPromiseRejectBlock)reject)
KM_NOARG(getTypingPrefs)
RCT_EXTERN_METHOD(setTypingPrefs:(BOOL)hapticsEnabled
                  autoCapEnabled:(BOOL)autoCapEnabled
                  doubleSpacePeriod:(BOOL)doubleSpacePeriod
                  keyboardHeightDp:(nonnull NSNumber *)keyboardHeightDp
                  KM_PROMISE)
KM_NOARG(readShorthandConfig)
RCT_EXTERN_METHOD(saveShorthandConfig:(NSString *)shorthand expansions:(NSString *)expansions KM_PROMISE)

@end

@interface RCT_EXTERN_MODULE(DyadPracticeInputManager, RCTViewManager)
RCT_EXPORT_VIEW_PROPERTY(onPracticeText, RCTDirectEventBlock)
RCT_EXPORT_VIEW_PROPERTY(wantsKeyboard, BOOL)
RCT_EXPORT_VIEW_PROPERTY(clearToken, NSNumber)
@end
