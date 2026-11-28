// Colour tokens of the "porce." look (docs/portrait-blackbar/index.html), with the low-contrast
// greys darkened to reach 4.5:1 on the light background.
export const c = {
  bg: '#F5F6F3',
  surface: '#FFFFFF',
  surface2: '#E7ECE8',
  line: '#DFE6DF',
  lineStrong: '#8E9C94',
  text: '#14201D',
  text2: '#5C6862',
  eyebrow: '#4A7262',
  bar: '#111918',
  barText: '#F5F7F2',
  barSub: '#AABBB3',
  mint: '#83D8B6',
  primary: '#137C62',
  onPrimary: '#FFFFFF',
  primarySoft: '#E5F3EC',
  primaryInk: '#0F6650',
  deep: '#183C35',
  deepSub: '#BFDCD0',
  deepWarn: '#F7CF85',
  warnBg: '#FBF0DD',
  warnLine: '#B87A22',
  warnText: '#6E440C',
  dangerBg: '#FFF0E9',
  dangerLine: '#C65A45',
  dangerText: '#8A3A2A',
  okBg: '#E3F3EB',
  okLine: '#2E8A6B',
  okText: '#1A5E48',
  neutBg: '#EEF1EE',
  neutLine: '#7F8C85',
  neutText: '#4A5650',
  photo: '#CED6D1',
  scrim: 'rgba(17,25,24,0.55)',
} as const;

export type Tone = 'ok' | 'warn' | 'danger' | 'info' | 'neutral';

export const tone: Record<Tone, { bg: string; fg: string; line: string }> = {
  ok: { bg: c.okBg, fg: c.okText, line: c.okLine },
  warn: { bg: c.warnBg, fg: c.warnText, line: c.warnLine },
  danger: { bg: c.dangerBg, fg: c.dangerText, line: c.dangerLine },
  info: { bg: c.primarySoft, fg: c.primaryInk, line: c.primary },
  neutral: { bg: c.neutBg, fg: c.neutText, line: c.neutLine },
};
