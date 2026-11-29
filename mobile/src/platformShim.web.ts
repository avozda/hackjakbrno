// react-native-web's Platform has no `constants`; HeroUI Native (ScrollShadow) reads
// Platform.constants.reactNativeVersion at import time and crashes the web build without it.
// Imported first in index.ts so it runs before HeroUI loads. Native uses platformShim.ts (no-op).
import { Platform } from 'react-native';

const platform = Platform as unknown as { constants?: Record<string, unknown> };
if (!platform.constants) {
  platform.constants = { reactNativeVersion: { major: 0, minor: 88, patch: 1 } };
}
