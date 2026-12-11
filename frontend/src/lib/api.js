export const API = "http://127.0.0.1:8000";

function headers() {
  return {
    "Content-Type": "application/json",
    Authorization: `Bearer ${localStorage.getItem("access_token")}`,
  };
}

async function check(response) {
  if (response.status === 401) {
    localStorage.clear();
    window.location.assign("/");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const text = typeof data.detail === "string" ? data.detail : "The request failed.";
    throw new Error(text);
  }
  return response;
}

export async function get(path) {
  return (await check(await fetch(API + path, { headers: headers() }))).json();
}

export async function post(path, body = {}) {
  const response = await fetch(API + path, { method: "POST", headers: headers(), body: JSON.stringify(body) });
  return (await check(response)).json();
}

/** Sends a form with files (multipart). The browser sets the content type. */
export async function upload(path, form) {
  const response = await fetch(API + path, {
    method: "POST",
    headers: { Authorization: `Bearer ${localStorage.getItem("access_token")}` },
    body: form,
  });
  return (await check(response)).json();
}

/** Reads a stream of JSON lines and calls onLine for each one. */
export async function stream(path, onLine, signal) {
  const response = await check(await fetch(API + path, { headers: headers(), signal }));
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const lines = (rest + decoder.decode(value, { stream: true })).split("\n");
    rest = lines.pop();
    lines.filter(Boolean).forEach((line) => onLine(JSON.parse(line)));
  }
}
