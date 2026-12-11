// Talks to the MediLink backend. Every call is for the signed-in patient only:
// the backend reads the patient ID from the signed token, never from the request.
import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

// On a phone, set EXPO_PUBLIC_API_URL to your computer's address, e.g. http://192.168.1.20:8000
// (and start the backend with --lan). The defaults work in a browser and in emulators.
const DEFAULT_URL = Platform.OS === 'android' ? 'http://10.0.2.2:8000' : 'http://localhost:8000';
export const API_URL = (process.env.EXPO_PUBLIC_API_URL || DEFAULT_URL).replace(/\/$/, '');

const KEY = 'medilink.patient.token';

// SecureStore keeps the token in the phone's keychain. It does not exist on the web.
export const tokenStore = {
  get: () => (Platform.OS === 'web' ? Promise.resolve(globalThis.localStorage?.getItem(KEY)) : SecureStore.getItemAsync(KEY)),
  set: (t) => (Platform.OS === 'web' ? Promise.resolve(globalThis.localStorage?.setItem(KEY, t)) : SecureStore.setItemAsync(KEY, t)),
  clear: () => (Platform.OS === 'web' ? Promise.resolve(globalThis.localStorage?.removeItem(KEY)) : SecureStore.deleteItemAsync(KEY)),
};

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

let token = null;
let onSignedOut = () => {};

export function setApiToken(t) {
  token = t;
}

export function whenSignedOut(fn) {
  onSignedOut = fn;
}

async function request(method, path, body) {
  let res;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, `Cannot reach MediLink at ${API_URL}. Is the backend running?`);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && token) onSignedOut();
    const detail = Array.isArray(data.detail) ? 'Please check what you typed.' : data.detail;
    throw new ApiError(res.status, detail || `Something went wrong (${res.status}).`);
  }
  return data;
}

export const api = {
  startLogin: (phoneOrEmail) => request('POST', '/patient/login/start', { phone_or_email: phoneOrEmail }),
  verifyLogin: (phoneOrEmail, code) => request('POST', '/patient/login/verify', { phone_or_email: phoneOrEmail, code }),
  me: () => request('GET', '/patient/me'),
  health: () => request('GET', '/patient/health'),
  appointments: () => request('GET', '/patient/appointments'),
  slots: () => request('GET', '/patient/slots'),
  requestVisit: (slotId, reason) => request('POST', '/patient/appointments', { slot_id: slotId, reason }),
  bills: () => request('GET', '/patient/bills'),
  activity: (before) => request('GET', `/patient/activity${before ? `?before=${before}` : ''}`),
  setAiAccess: (allowed) => request('PUT', '/patient/privacy', { ai_access: allowed }),
};
