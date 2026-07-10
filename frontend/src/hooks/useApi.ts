const BASE = '/api';

/**
 * Read the dashboard bearer token from localStorage.
 * Set via `localStorage.setItem('godzillabot_token', '<token>')` in the browser console.
 * Returns an empty string when no token is configured (auth not required by backend).
 */
export function getAuthToken(): string {
  try {
    return localStorage.getItem('godzillabot_token') ?? '';
  } catch {
    // localStorage can throw in private-mode / sandboxed contexts
    return '';
  }
}

/**
 * Returns an Authorization header object when a token is configured, else {}.
 */
export function getAuthHeaders(): Record<string, string> {
  const token = getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const mergedHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...getAuthHeaders(),
    ...((options?.headers as Record<string, string> | undefined) ?? {}),
  };
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers: mergedHeaders,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`API ${res.status}: ${text}`);
  }
  // Handle empty / non-JSON responses gracefully.
  const text = await res.text();
  if (!text) {
    return null as unknown as T;
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(`API ${res.status}: response was not valid JSON`);
  }
}
