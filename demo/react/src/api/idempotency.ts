function randomIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (char) => {
    const value = Math.floor(Math.random() * 16);
    return (char === 'x' ? value : (value & 0x3) | 0x8).toString(16);
  });
}

async function signatureFor(value: string): Promise<string> {
  if (typeof crypto !== 'undefined' && crypto.subtle) {
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
    return Array.from(new Uint8Array(bytes), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash = Math.imul(hash ^ value.charCodeAt(index), 16777619);
  }
  return (hash >>> 0).toString(16);
}

function serializeBodyForSignature(body: unknown): string {
  if (body instanceof FormData) {
    const entries: Array<[string, unknown]> = [];
    body.forEach((value, key) => {
      if (value instanceof File) {
        entries.push([key, { name: value.name, size: value.size, type: value.type }]);
      } else {
        entries.push([key, value]);
      }
    });
    return JSON.stringify(entries);
  }
  return JSON.stringify(body);
}

export async function acquireIdempotencyIntent(
  namespace: 'phase5' | 'accounting' | 'inventory',
  scopeParts: string[],
  method: 'POST' | 'PATCH' | 'DELETE',
  path: string,
  body: unknown,
  unavailableMessage: string,
): Promise<{ key: string; storageKey: string }> {
  const stableBody = serializeBodyForSignature(body);
  const signature = await signatureFor([...scopeParts, method, path, stableBody].join('\n'));
  const storageKey = `virms.${namespace}.intent.${scopeParts.join('.')}.${signature}`;
  try {
    const existing = sessionStorage.getItem(storageKey);
    const key = existing ?? randomIdempotencyKey();
    if (!existing) {
      sessionStorage.setItem(storageKey, key);
    }
    return { key, storageKey };
  } catch {
    throw new Error(unavailableMessage);
  }
}

export function releaseIdempotencyIntent(storageKey: string, key: string): void {
  try {
    if (sessionStorage.getItem(storageKey) === key) {
      sessionStorage.removeItem(storageKey);
    }
  } catch {
    // Server idempotency remains authoritative if browser cleanup is unavailable.
  }
}

export function clearBrowserAuthSessionState(): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem('virms:activeRoute');
    const keysToDelete: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const k = window.sessionStorage.key(i);
      if (k && k.startsWith('virms.') && k.includes('.intent.')) {
        keysToDelete.push(k);
      }
    }
    for (const k of keysToDelete) {
      window.sessionStorage.removeItem(k);
    }
  } catch {
    // Ignore storage access errors in restricted modes.
  }
}
