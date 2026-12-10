"use strict";

const fs = require("node:fs");
const path = require("node:path");
const lucide = require("lucide-static");

const names = [
  "arrow-down", "arrow-left", "arrow-right", "arrow-up", "arrow-up-right",
  "bell", "chart-no-axes-combined", "check", "circle", "circle-check",
  "clipboard-check", "database", "eye", "eye-off", "file-spreadsheet",
  "flask-conical", "hard-drive", "key-round", "log-out", "moon",
  "refresh-cw", "scale", "settings-2", "shield-alert", "shield-check",
  "sun", "trending-down", "trending-up", "triangle-alert",
  "user-round-search", "users", "x"
];

const toExportName = name => name.split("-")
  .map(part => part[0].toUpperCase() + part.slice(1))
  .join("");
const symbols = names.map(name => {
  const source = lucide[toExportName(name)];
  if (!source) throw new Error(`Lucide icon is missing: ${name}`);
  const match = source.match(/<svg\b([^>]*)>([\s\S]*?)<\/svg>/);
  if (!match) throw new Error(`Lucide icon has invalid SVG markup: ${name}`);
  const attrs = Array.from(match[1].matchAll(/([\w-]+)="([^"]*)"/g))
    .filter(([, key]) => !["class", "xmlns", "width", "height"].includes(key))
    .map(([, key, value]) => `${key}="${value}"`)
    .join(" ");
  return `<symbol id="${name}" ${attrs}>${match[2].trim()}</symbol>`;
}).join("\n");

const outputPath = path.join(__dirname, "..", "frontend", "icons.svg");
fs.writeFileSync(outputPath, `<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true">\n<!-- Generated from lucide-static; see package-lock.json and its ISC license. -->\n${symbols}\n</svg>\n`);
console.log(`Generated ${names.length} Lucide symbols at ${outputPath}`);
