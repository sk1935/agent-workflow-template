// Local engine API: token handling, JSON reads and writes, and the SSE change stream.
import { state } from "./util.js";

const TOKEN_KEY = "awf.token:" + location.port;

// The token arrives once in the address (#token=…) and is kept for this tab only.
export function takeToken(params) {
  const fromHash = params.get("token");
  if (fromHash) {
    sessionStorage.setItem(TOKEN_KEY, fromHash);
    params.delete("token");
  }
  return sessionStorage.getItem(TOKEN_KEY) || "";
}
let token = "";
export const setToken = (value) => { token = value; };
export const getToken = () => token;
// Forget only the token that failed, so a newer one pasted meanwhile survives.
export const forgetToken = (failed) => {
  if (sessionStorage.getItem(TOKEN_KEY) === failed) sessionStorage.removeItem(TOKEN_KEY);
  if (token === failed) token = "";
};

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message || code || String(status));
    this.status = status;
    this.code = code || (status === 0 ? "network" : "other");
  }
}

export async function api(path, body) {
  const sent = token;
  const init = { cache: "no-store", headers: {} };
  if (sent) init.headers["X-Engine-Token"] = sent;
  if (body !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let r;
  try {
    r = await fetch(path, init);
  } catch {
    throw new ApiError(0, "network");
  }
  let data = null;
  try { data = await r.json(); } catch { /* non-JSON error page */ }
  if (!r.ok) {
    const err = new ApiError(r.status, data?.code, data?.error);
    err.token = sent;
    throw err;
  }
  return data;
}

export const P = (rest = "") => `/api/projects/${encodeURIComponent(state.project)}${rest}`;
export const T = (taskId, rest = "") => P(`/tasks/${encodeURIComponent(taskId)}${rest}`);

// One EventSource for the whole page. hello → full refresh; change → refresh that project.
// EventSource hides status codes, so a closed stream is probed once with a plain request:
// 401 means the token is gone (onRejected), anything else retries later.
export function listen({ onHello, onChange, onDown, onRejected }) {
  let es = null;
  let retry = 0;
  let stopped = false;
  const open = () => {
    if (stopped) return;
    const sent = token;
    es = new EventSource("/api/events" + (sent ? `?token=${encodeURIComponent(sent)}` : ""));
    es.addEventListener("hello", () => { retry = 0; onHello(); });
    es.addEventListener("change", (e) => {
      try { onChange(JSON.parse(e.data).project); } catch { onChange(null); }
    });
    es.onerror = () => {
      onDown();
      // The browser retries on its own unless the server refused the stream (e.g. 401).
      if (es.readyState === EventSource.CLOSED) {
        es.close();
        clearTimeout(retry);
        api("/api/meta").then(
          () => { retry = setTimeout(open, 3000); },
          (e) => {
            if (e.code === "unauthorized" && e.token === sent) onRejected(sent);
            else retry = setTimeout(open, 3000);
          });
      }
    };
  };
  open();
  return () => { stopped = true; clearTimeout(retry); es?.close(); };
}
