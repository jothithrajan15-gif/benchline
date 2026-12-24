export type ApiError = Error & { status?: number; data?: unknown };

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path.startsWith('/api') ? path : `/api${path}`, {
      ...options,
      credentials: 'include',
      headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
    });
  } catch (cause) {
    const error = new Error('Could not reach BENCHLINE. Check your connection and try again.') as ApiError;
    error.status = 0;
    throw error;
  }
  const contentType = response.headers.get('content-type') || '';
  const body = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof body === 'object' && body && 'detail' in body ? (body as any).detail : body;
    const error = new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`) as ApiError;
    error.status = response.status; error.data = body; throw error;
  }
  return body as T;
}

export const wsUrl = (path: string) => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}`;
