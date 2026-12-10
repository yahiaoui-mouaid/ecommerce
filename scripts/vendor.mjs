// Copy browser libraries and fonts from node_modules into static/vendor so they are served
// from our own domain (no third-party CDN: better privacy, works under a strict CSP).
import { cpSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";

const files = {
  "node_modules/htmx.org/dist/htmx.min.js": "js/htmx.min.js",
  "node_modules/@alpinejs/csp/dist/cdn.min.js": "js/alpine-csp.min.js",
  "node_modules/@fontsource-variable/plus-jakarta-sans/files/plus-jakarta-sans-latin-wght-normal.woff2":
    "fonts/plus-jakarta-sans-latin.woff2",
  "node_modules/@fontsource-variable/plus-jakarta-sans/files/plus-jakarta-sans-latin-ext-wght-normal.woff2":
    "fonts/plus-jakarta-sans-latin-ext.woff2",
  "node_modules/@fontsource/cormorant-garamond/files/cormorant-garamond-latin-600-normal.woff2":
    "fonts/cormorant-garamond-latin-600.woff2",
  "node_modules/@fontsource/cormorant-garamond/files/cormorant-garamond-latin-700-normal.woff2":
    "fonts/cormorant-garamond-latin-700.woff2",
  "node_modules/@fontsource/cormorant-garamond/files/cormorant-garamond-latin-ext-600-normal.woff2":
    "fonts/cormorant-garamond-latin-ext-600.woff2",
  "node_modules/@fontsource/cormorant-garamond/files/cormorant-garamond-latin-ext-700-normal.woff2":
    "fonts/cormorant-garamond-latin-ext-700.woff2",
  "node_modules/@fontsource/ibm-plex-sans-arabic/files/ibm-plex-sans-arabic-arabic-400-normal.woff2":
    "fonts/ibm-plex-sans-arabic-400.woff2",
  "node_modules/@fontsource/ibm-plex-sans-arabic/files/ibm-plex-sans-arabic-arabic-600-normal.woff2":
    "fonts/ibm-plex-sans-arabic-600.woff2",
  "node_modules/@fontsource/ibm-plex-sans-arabic/files/ibm-plex-sans-arabic-arabic-700-normal.woff2":
    "fonts/ibm-plex-sans-arabic-700.woff2",
};

for (const [from, to] of Object.entries(files)) {
  const dest = join("static/vendor", to);
  mkdirSync(dirname(dest), { recursive: true });
  cpSync(from, dest);
}
console.log(`vendor: ${Object.keys(files).length} files copied to static/vendor`);
