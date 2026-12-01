import assert from 'node:assert/strict';
import test from 'node:test';

for (const initial of ['light', 'dark']) {
  test(`system appearance starts ${initial}, ignores storage, and follows live changes`, async () => {
    let dark = initial === 'dark';
    const listeners = new Set();
    const query = {
      get matches() { return dark; },
      addEventListener(type, listener) { assert.equal(type, 'change'); listeners.add(listener); },
      removeEventListener(type, listener) { assert.equal(type, 'change'); listeners.delete(listener); },
    };
    globalThis.window = { matchMedia: () => query };
    Object.defineProperty(window, 'localStorage', { get() { throw new Error('Appearance must not consult stored preferences'); } });
    globalThis.document = { documentElement: { dataset: {} } };
    const appearance = await import(`../src/lib/systemAppearance.ts?initial=${initial}`);
    assert.equal(appearance.getSystemAppearance(), initial);
    assert.equal(document.documentElement.dataset.theme, initial);
    let updates = 0;
    const unsubscribe = appearance.subscribeSystemAppearance(() => updates++);
    dark = !dark;
    listeners.forEach(listener => listener());
    assert.equal(appearance.getSystemAppearance(), dark ? 'dark' : 'light');
    assert.equal(document.documentElement.dataset.theme, dark ? 'dark' : 'light');
    assert.equal(updates, 1);
    unsubscribe();
    dark = !dark;
    listeners.forEach(listener => listener());
    assert.equal(updates, 1);
  });
}

test('missing browser media support falls back to light', async () => {
  globalThis.window = {};
  globalThis.document = { documentElement: { dataset: {} } };
  const appearance = await import('../src/lib/systemAppearance.ts?fallback');
  assert.equal(appearance.getSystemAppearance(), 'light');
  assert.equal(document.documentElement.dataset.theme, 'light');
  assert.doesNotThrow(() => appearance.subscribeSystemAppearance(() => {})());
});
