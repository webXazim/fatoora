/** Authentication may return only to a path on the current service. */
export function safeAuthReturnPath(value: string | null | undefined, fallback = '/') {
  const candidate = (value || '').trim();
  const unsafeCharacter = Array.from(candidate).some(character => character === '\\' || character.charCodeAt(0) <= 0x20 || character.charCodeAt(0) === 0x7f);
  if (!candidate.startsWith('/') || candidate.startsWith('//') || unsafeCharacter) return fallback;
  try {
    const target = new URL(candidate, 'https://auth.invalid');
    if (target.origin !== 'https://auth.invalid') return fallback;
    return target.pathname + target.search + target.hash;
  } catch { return fallback; }
}
