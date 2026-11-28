// Uniwind (Tailwind v4 for React Native) powers HeroUI Native's className styling.
// withUniwindConfig must stay the outermost wrapper.
const fs = require('fs');
const path = require('path');
const { getDefaultConfig } = require('expo/metro-config');
const { withUniwindConfig } = require('uniwind/metro');

const config = getDefaultConfig(__dirname);

// Dev screenshot bridge (src/dev/DevBridge.tsx): lets someone at the PC see the app running on
// a phone. The app polls GET /__dev/command and uploads screenshots to POST /__dev/shot; files
// live in mobile/.dev-shots/ (git-ignored). Only the dev server has these routes.
const SHOTS = path.join(__dirname, '.dev-shots');
const COMMAND = path.join(SHOTS, 'command.json');

function devBridge(req, res, next) {
  const url = (req.url || '').split('?')[0];
  if (url === '/__dev/command' && req.method === 'GET') {
    let body = '{}';
    try {
      body = fs.readFileSync(COMMAND, 'utf8');
      fs.unlinkSync(COMMAND); // one-shot: each command runs once
    } catch {}
    res.setHeader('Content-Type', 'application/json');
    return res.end(body);
  }
  if (url === '/__dev/shot' && req.method === 'POST') {
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
      try {
        const { name, data } = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        const safe = String(name).replace(/[^a-zA-Z0-9_-]/g, '_').slice(0, 80) || 'shot';
        fs.mkdirSync(SHOTS, { recursive: true });
        fs.writeFileSync(path.join(SHOTS, `${safe}.jpg`), Buffer.from(String(data), 'base64'));
        res.end('ok');
      } catch (e) {
        res.statusCode = 400;
        res.end(String(e));
      }
    });
    return undefined;
  }
  return next();
}

config.server = {
  ...config.server,
  enhanceMiddleware: (metroMiddleware) => (req, res, next) => devBridge(req, res, () => metroMiddleware(req, res, next)),
};

module.exports = withUniwindConfig(config, {
  cssEntryFile: './global.css',
  dtsFile: './src/uniwind-types.d.ts',
});
