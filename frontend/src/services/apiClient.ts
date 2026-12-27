export const API_BASE = "/api/v1";

export class ApiError extends Error {
  code: string;
  status: number;
  details?: unknown;

  constructor(message: string, status: number, code = "api_error", details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

async function parseError(resp: Response): Promise<ApiError> {
  try {
    const body = await resp.json();
    if (body?.error?.message) {
      return new ApiError(body.error.message, resp.status, body.error.code, body.error.details);
    }
    if (body?.detail) {
      return new ApiError(
        typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail),
        resp.status
      );
    }
  } catch {
    // fall through
  }
  return new ApiError(resp.statusText || `HTTP ${resp.status}`, resp.status);
}

export async function apiRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_BASE}${path}`;
  const isFormData = init?.body instanceof FormData;
  const hasJsonBody = init?.body !== undefined && !isFormData;
  const headers: HeadersInit = hasJsonBody
    ? { "Content-Type": "application/json", ...(init?.headers || {}) }
    : { ...(init?.headers || {}) };

  const resp = await fetch(url, { ...init, headers });
  if (!resp.ok) {
    throw await parseError(resp);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  get: <T>(path: string) => apiRequest<T>(path, { method: "GET" }),
  post: <T>(path: string, body?: unknown) =>
    apiRequest<T>(path, {
      method: "POST",
      body: body instanceof FormData ? body : body !== undefined ? JSON.stringify(body) : undefined,
    }),
  patch: <T>(path: string, body: unknown) =>
    apiRequest<T>(path, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  put: <T>(path: string, body: unknown) =>
    apiRequest<T>(path, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  delete: <T = void>(path: string) => apiRequest<T>(path, { method: "DELETE" }),
};

export function uploadWithProgress<T>(
  path: string,
  formData: FormData,
  onProgress: (info: { loaded: number; total: number; percent: number }) => void
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}${path}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && e.total > 0) {
        onProgress({
          loaded: e.loaded,
          total: e.total,
          percent: Math.min(100, Math.round((e.loaded / e.total) * 100)),
        });
      }
    };
    xhr.onload = () => {
      try {
        const parsed = xhr.responseText ? JSON.parse(xhr.responseText) : undefined;
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(parsed as T);
        } else {
          const msg = parsed?.error?.message || parsed?.detail || xhr.statusText || `HTTP ${xhr.status}`;
          reject(new ApiError(msg, xhr.status, parsed?.error?.code));
        }
      } catch {
        reject(new ApiError(xhr.statusText || `HTTP ${xhr.status}`, xhr.status));
      }
    };
    xhr.onerror = () => reject(new ApiError("Network error while uploading file.", 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled.", 0));
    xhr.send(formData);
  });
}

export interface SSEHandlers {
  onMeta?: (data: Record<string, unknown>) => void;
  onDelta?: (content: string) => void;
  onDone?: (data: Record<string, unknown>) => void;
  onError?: (message: string) => void;
  onEvent?: (eventName: string, data: Record<string, unknown>) => void;
}

export async function streamSSE(
  path: string,
  body: FormData | undefined,
  handlers: SSEHandlers,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    body,
    signal,
  });
  if (!resp.ok) {
    const err = await parseError(resp);
    handlers.onError?.(err.message);
    return;
  }
  if (!resp.body) {
    handlers.onError?.("Streaming response body unavailable.");
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const processEventBlock = (block: string) => {
    const lines = block.split("\n");
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of lines) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) return;
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(dataLines.join("\n"));
    } catch {
      return;
    }
    if (eventName === "meta") handlers.onMeta?.(parsed);
    else if (eventName === "delta") handlers.onDelta?.(String(parsed.content ?? ""));
    else if (eventName === "done") handlers.onDone?.(parsed);
    else if (eventName === "error") handlers.onError?.(String(parsed.message ?? "Streaming error"));
    handlers.onEvent?.(eventName, parsed);
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sepIdx = buffer.indexOf("\n\n");
    while (sepIdx !== -1) {
      const block = buffer.slice(0, sepIdx).trim();
      buffer = buffer.slice(sepIdx + 2);
      if (block) processEventBlock(block);
      sepIdx = buffer.indexOf("\n\n");
    }
  }
  if (buffer.trim()) {
    processEventBlock(buffer.trim());
  }
}

export function createEventSocket(onEvent: (event: { type: string; payload: Record<string, unknown> }) => void) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${protocol}//${window.location.host}/api/v1/ws/events`;
  let socket: WebSocket | null = null;
  let closedByClient = false;
  let reconnectTimer: number | null = null;

  const connect = () => {
    if (closedByClient) return;
    try {
      socket = new WebSocket(wsUrl);
      socket.onmessage = (msg) => {
        try {
          const data = JSON.parse(msg.data);
          if (data?.type) onEvent(data);
        } catch {
          // ignore malformed frames
        }
      };
      socket.onclose = () => {
        if (!closedByClient) {
          reconnectTimer = window.setTimeout(connect, 3000);
        }
      };
      socket.onerror = () => {
        socket?.close();
      };
    } catch {
      reconnectTimer = window.setTimeout(connect, 4000);
    }
  };

  connect();
  return () => {
    closedByClient = true;
    if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
    socket?.close();
  };
}
