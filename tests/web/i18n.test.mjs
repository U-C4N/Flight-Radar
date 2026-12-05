// Translations of the web page: six languages, identical keys, no empty strings.
import { test } from "node:test";
import assert from "node:assert/strict";

import { LANGUAGES, LANGUAGE_NAMES, translations, t } from "../../static/js/i18n.js";

const EXPECTED = ["en", "tr", "de", "es", "fr", "ru"];

test("exactly the six languages", () => {
  assert.deepEqual([...LANGUAGES].sort(), [...EXPECTED].sort());
  assert.deepEqual(Object.keys(translations).sort(), [...EXPECTED].sort());
  for (const code of EXPECTED) {
    assert.equal(typeof LANGUAGE_NAMES[code], "string");
    assert.ok(LANGUAGE_NAMES[code].length > 0);
  }
});

test("identical key sets in every language", () => {
  const reference = Object.keys(translations.en).sort();
  assert.ok(reference.length > 40, "English should hold the full page vocabulary");
  for (const code of EXPECTED) {
    assert.deepEqual(Object.keys(translations[code]).sort(), reference, `keys differ in ${code}`);
  }
});

test("no empty strings", () => {
  for (const code of EXPECTED) {
    for (const [key, value] of Object.entries(translations[code])) {
      assert.equal(typeof value, "string", `${code}.${key} is not a string`);
      assert.ok(value.trim().length > 0, `${code}.${key} is empty`);
    }
  }
});

test("placeholders match English", () => {
  const holes = (s) => (s.match(/\{\w+\}/g) || []).sort();
  for (const code of EXPECTED) {
    for (const key of Object.keys(translations.en)) {
      assert.deepEqual(holes(translations[code][key]), holes(translations.en[key]), `${code}.${key}`);
    }
  }
});

test("t interpolates and falls back", () => {
  assert.equal(t("en", "alertRadius"), translations.en.alertRadius);
  assert.equal(t("xx", "alertRadius"), translations.en.alertRadius);
  assert.equal(t("en", "no_such_key"), "no_such_key");
  assert.match(t("en", "retryIn", { s: 42 }), /42/);
});
