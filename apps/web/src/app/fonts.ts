// apps/web/src/app/fonts.ts
//
// The canvas's three typefaces through next/font, from the Fontsource packages on npm, so the build fetches nothing
// from Google Fonts: Source Serif 4 (headings, 600), IBM Plex Sans (text, 400/500/600) and IBM Plex Mono (refs, codes,
// times; 400/500). Each family loads the latin, latin-ext and cyrillic subsets (all three packages offer them) with
// Fontsource's unicode ranges, so a browser fetches a subset's file only when a page uses one of its characters.
//
// next/font/local gives every file in a call the same declarations, so each subset is its own call with its own CSS
// variable. styles/globals.css stacks them cyrillic, latin-ext, latin: latin's variable ends in its metric-matched
// fallback face, which would otherwise draw Cyrillic and extended Latin before their own faces. Only latin is
// preloaded and gets fallback metrics; the others load on first use. next/font takes only literal arguments, so each
// call spells out its range.

import localFont from "next/font/local";

// ---- Source Serif 4 ----

export const sourceSerif = localFont({
  src: "../../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-latin-wght-normal.woff2",
  weight: "200 900",
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD" }],
  variable: "--font-source-serif",
  fallback: ["Georgia", "Times New Roman", "serif"],
});

export const sourceSerifExt = localFont({
  src: "../../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-latin-ext-wght-normal.woff2",
  weight: "200 900",
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C4,U+2113,U+2C60-2C7F,U+A720-A7FF" }],
  variable: "--font-source-serif-ext",
  preload: false,
  adjustFontFallback: false,
});

export const sourceSerifCyrillic = localFont({
  src: "../../node_modules/@fontsource-variable/source-serif-4/files/source-serif-4-cyrillic-wght-normal.woff2",
  weight: "200 900",
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116" }],
  variable: "--font-source-serif-cyrillic",
  preload: false,
  adjustFontFallback: false,
});

// ---- IBM Plex Sans ----

export const plexSans = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-500-normal.woff2", weight: "500" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2", weight: "600" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD" }],
  variable: "--font-plex-sans",
  fallback: ["Segoe UI", "system-ui", "sans-serif"],
});

export const plexSansExt = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-ext-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-ext-500-normal.woff2", weight: "500" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-ext-600-normal.woff2", weight: "600" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF" }],
  variable: "--font-plex-sans-ext",
  preload: false,
  adjustFontFallback: false,
});

export const plexSansCyrillic = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-cyrillic-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-cyrillic-500-normal.woff2", weight: "500" },
    { path: "../../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-cyrillic-600-normal.woff2", weight: "600" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116" }],
  variable: "--font-plex-sans-cyrillic",
  preload: false,
  adjustFontFallback: false,
});

// ---- IBM Plex Mono ----

export const plexMono = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-500-normal.woff2", weight: "500" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD" }],
  variable: "--font-plex-mono",
  fallback: ["ui-monospace", "Consolas", "monospace"],
});

export const plexMonoExt = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-ext-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-ext-500-normal.woff2", weight: "500" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF" }],
  variable: "--font-plex-mono-ext",
  preload: false,
  adjustFontFallback: false,
});

export const plexMonoCyrillic = localFont({
  src: [
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-cyrillic-400-normal.woff2", weight: "400" },
    { path: "../../node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-cyrillic-500-normal.woff2", weight: "500" },
  ],
  style: "normal",
  display: "swap",
  declarations: [{ prop: "unicode-range", value: "U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116" }],
  variable: "--font-plex-mono-cyrillic",
  preload: false,
  adjustFontFallback: false,
});

// ---- All variables, for <html> ----

export const fontVariables = [
  sourceSerif,
  sourceSerifExt,
  sourceSerifCyrillic,
  plexSans,
  plexSansExt,
  plexSansCyrillic,
  plexMono,
  plexMonoExt,
  plexMonoCyrillic,
]
  .map((font) => font.variable)
  .join(" ");
