// Uniwind (Tailwind v4 for React Native) powers HeroUI Native's className styling.
// withUniwindConfig must stay the outermost wrapper.
const { getDefaultConfig } = require('expo/metro-config');
const { withUniwindConfig } = require('uniwind/metro');

const config = getDefaultConfig(__dirname);

module.exports = withUniwindConfig(config, {
  cssEntryFile: './global.css',
  dtsFile: './src/uniwind-types.d.ts',
});
