#!/usr/bin/env node
// The translation sheets -> what the app ships with.
//
//   node scripts/i18n.mjs                 locales/strings.csv -> src/i18n/strings.ts, locales/dishes.csv -> src/i18n/dishes.ts
//   node scripts/i18n.mjs --pull          first download the Google Sheets (I18N_SHEET_URL, I18N_DISHES_URL)
//   node scripts/i18n.mjs --sync-dishes   first add the kitchen's dishes missing in locales/dishes.csv
//                                         (from the FNUSA recipe CSV, or the path given after the flag)
//
// Both sheets have the columns key, context, then one column per language (cs first: the source).
// strings.csv: app texts by key. dishes.csv: key = the recipe name exactly as the kitchen writes it
// (what the server sends), en/uk = a clean dish name for patients and nurses.
// Google Sheets: File > Import the CSV; for --pull set the URLs to
// https://docs.google.com/spreadsheets/d/<id>/export?format=csv&gid=<tab id> (sheet shared "anyone with the link").
// An empty cell falls back to Czech in the app; a placeholder ({n}) missing in a translation fails the build.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const SHEETS = {
  strings: { csv: join(root, 'locales/strings.csv'), out: join(root, 'src/i18n/strings.ts'), url: 'I18N_SHEET_URL' },
  dishes: { csv: join(root, 'locales/dishes.csv'), out: join(root, 'src/i18n/dishes.ts'), url: 'I18N_DISHES_URL' },
};
const KITCHEN = join(root, '../hack-jak-brno-kolik-toho-pacient-snedl/nutricni-hodnoty-receptury-doplnene.csv');

function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = '';
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        field += '"';
        i++;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ',') {
      row.push(field);
      field = '';
    } else if (c === '\n' || c === '\r') {
      if (c === '\r' && text[i + 1] === '\n') i++;
      row.push(field);
      if (row.some((f) => f !== '')) rows.push(row);
      row = [];
      field = '';
    } else field += c;
  }
  row.push(field);
  if (row.some((f) => f !== '')) rows.push(row);
  return rows;
}

const readCsv = (path) => parseCsv(readFileSync(path, 'utf8').replace(/^﻿/, ''));
const toCsv = (rows) => rows.map((r) => r.map((f) => `"${String(f).replace(/"/g, '""')}"`).join(',')).join('\n') + '\n';
const placeholders = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');
const fail = (message) => {
  console.error(message);
  process.exit(1);
};

if (process.argv.includes('--pull')) {
  for (const sheet of Object.values(SHEETS)) {
    const url = process.env[sheet.url];
    if (!url) {
      console.warn(`${sheet.url} not set, keeping ${sheet.csv}`);
      continue;
    }
    const res = await fetch(url);
    if (!res.ok) fail(`Download failed: HTTP ${res.status} (${sheet.url})`);
    writeFileSync(sheet.csv, (await res.text()).replace(/^﻿/, ''));
    console.log(`Downloaded ${sheet.csv}`);
  }
}

// New dishes from the kitchen's recipe list, appended with empty translations (translate, then build).
const syncAt = process.argv.indexOf('--sync-dishes');
if (syncAt !== -1) {
  const source = process.argv[syncAt + 1] && !process.argv[syncAt + 1].startsWith('--') ? process.argv[syncAt + 1] : KITCHEN;
  const [head, ...recipes] = readCsv(source);
  const nameAt = head.indexOf('receptura');
  const mealAt = head.indexOf('jidlo_nazev');
  if (nameAt === -1) fail(`${source}: no column "receptura"`);
  const sheet = existsSync(SHEETS.dishes.csv) ? readCsv(SHEETS.dishes.csv) : [['key', 'context', 'cs', 'en', 'uk']];
  const known = new Set(sheet.slice(1).map((r) => r[0]));
  let added = 0;
  for (const r of recipes) {
    const name = r[nameAt];
    if (!name || known.has(name)) continue;
    known.add(name);
    sheet.push([name, mealAt === -1 ? '' : r[mealAt], name, ...sheet[0].slice(3).map(() => '')]);
    added++;
  }
  writeFileSync(SHEETS.dishes.csv, toCsv(sheet));
  console.log(`${SHEETS.dishes.csv}: ${added} new dishes`);
}

function load(path) {
  const [header, ...rows] = readCsv(path);
  const langs = header.slice(2).map((h) => h.trim()).filter(Boolean);
  if (header[0] !== 'key' || header[1] !== 'context' || langs[0] !== 'cs') fail(`${path}: expected the columns key, context, cs, <other languages>`);
  const table = Object.fromEntries(langs.map((l) => [l, {}]));
  const errors = [];
  const missing = Object.fromEntries(langs.map((l) => [l, 0]));
  for (const [n, row] of rows.entries()) {
    const key = row[0]?.trim();
    if (!key) continue;
    if (key in table.cs) errors.push(`line ${n + 2}: duplicate key ${key}`);
    const source = row[2] ?? '';
    if (!source) errors.push(`line ${n + 2}: ${key} has no Czech text`);
    langs.forEach((lang, i) => {
      const value = row[i + 2] ?? '';
      if (!value) {
        missing[lang]++;
        return;
      }
      if (placeholders(value) !== placeholders(source)) errors.push(`line ${n + 2}: ${key} [${lang}] placeholders {${placeholders(value)}} != {${placeholders(source)}}`);
      table[lang][key] = value;
    });
  }
  if (errors.length) fail(`${path}:\n${errors.join('\n')}`);
  return { langs, table, missing };
}

function report(out, { langs, table, missing }) {
  console.log(`${out}: ${Object.keys(table.cs).length} keys; ${langs.map((l) => `${l} ${Object.keys(table[l]).length}`).join(', ')}`);
  for (const l of langs) if (missing[l]) console.warn(`  ${l}: ${missing[l]} empty, shown in Czech`);
}

const indent = (value) => JSON.stringify(value, null, 2).replace(/\n/g, '\n  ');
const HEADER = (csv) => `// Generated by scripts/i18n.mjs from locales/${csv}. Edit the sheet, then run \`npm run i18n\`.\n/* eslint-disable */\n`;

const strings = load(SHEETS.strings.csv);
writeFileSync(
  SHEETS.strings.out,
  HEADER('strings.csv') +
    `export const CS = ${JSON.stringify(strings.table.cs, null, 2)} as const;\n\n` +
    `export type StringKey = keyof typeof CS;\n\n` +
    `export const STRINGS: Record<${strings.langs.map((l) => `'${l}'`).join(' | ')}, Partial<Record<StringKey, string>>> = {\n` +
    strings.langs.map((l) => `  ${l}: ${indent(strings.table[l])},`).join('\n') +
    `\n};\n`,
);
report(SHEETS.strings.out, strings);

// Czech is left out: the app cleans the kitchen's own name (dishName in src/text.ts).
const dishes = load(SHEETS.dishes.csv);
const others = dishes.langs.slice(1);
writeFileSync(
  SHEETS.dishes.out,
  HEADER('dishes.csv') +
    `export const DISHES: Record<${others.map((l) => `'${l}'`).join(' | ')}, Record<string, string>> = {\n` +
    others.map((l) => `  ${l}: ${indent(dishes.table[l])},`).join('\n') +
    `\n};\n`,
);
report(SHEETS.dishes.out, dishes);
