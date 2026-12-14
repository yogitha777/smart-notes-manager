const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL?.replace(/\/$/, "") || "http://127.0.0.1:8000";

export const TOKEN_STORAGE_KEY = "smart_notes_access_token";

let unauthorizedHandler = null;

export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
}

export function getStoredToken() {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

function extractErrorMessage(data, fallbackStatus) {
  if (!data) {
    return `Request failed (${fallbackStatus})`;
  }
  if (typeof data.detail === "string") {
    return data.detail;
  }
  if (Array.isArray(data.detail) && data.detail.length > 0) {
    return data.detail
      .map((item) => {
        const msg = item?.msg || "Invalid value";
        return msg.replace(/^Value error,\s*/i, "");
      })
      .join(" ");
  }
  if (typeof data.message === "string") {
    return data.message;
  }
  return `Request failed (${fallbackStatus})`;
}

export async function apiRequest(path, options = {}) {
  const { method = "GET", body, token = getStoredToken(), headers = {} } = options;

  const requestHeaders = { ...headers };
  if (token) {
    requestHeaders.Authorization = `Bearer ${token}`;
  }
  if (body !== undefined && !(body instanceof FormData)) {
    requestHeaders["Content-Type"] = "application/json";
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers: requestHeaders,
    body:
      body === undefined
        ? undefined
        : body instanceof FormData
        ? body
        : JSON.stringify(body),
  });

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json();
  }

  if (!response.ok) {
    if (response.status === 401 && token && typeof unauthorizedHandler === "function") {
      unauthorizedHandler();
    }
    const error = new Error(extractErrorMessage(data, response.status));
    error.status = response.status;
    error.data = data;
    throw error;
  }

  return data;
}

export const authApi = {
  register: (payload) =>
    apiRequest("/api/auth/register", { method: "POST", body: payload, token: null }),
  login: (payload) =>
    apiRequest("/api/auth/login", { method: "POST", body: payload, token: null }),
  logout: () => apiRequest("/api/auth/logout", { method: "POST" }),
  me: () => apiRequest("/api/auth/me"),
  forgotPassword: (email) =>
    apiRequest("/api/auth/forgot-password", {
      method: "POST",
      body: { email },
      token: null,
    }),
  resetPassword: (payload) =>
    apiRequest("/api/auth/reset-password", {
      method: "POST",
      body: payload,
      token: null,
    }),
  changePassword: (payload) =>
    apiRequest("/api/auth/change-password", { method: "POST", body: payload }),
};

export const usersApi = {
  getProfile: () => apiRequest("/api/users/me"),
  updateProfile: (payload) =>
    apiRequest("/api/users/me", { method: "PATCH", body: payload }),
  searchByEmail: (email) =>
    apiRequest(`/api/users/search?email=${encodeURIComponent(email.trim())}`),
};

export const dashboardApi = {
  getSummary: () => apiRequest("/api/dashboard"),
};

export const subjectsApi = {
  list: ({ sort = "recent", search = "" } = {}) => {
    const params = new URLSearchParams();
    if (sort) params.set("sort", sort);
    if (search.trim()) params.set("search", search.trim());
    const qs = params.toString();
    return apiRequest(`/api/subjects${qs ? `?${qs}` : ""}`);
  },
  create: (payload) =>
    apiRequest("/api/subjects", { method: "POST", body: payload }),
  get: (subjectId) => apiRequest(`/api/subjects/${subjectId}`),
  update: (subjectId, payload) =>
    apiRequest(`/api/subjects/${subjectId}`, { method: "PATCH", body: payload }),
  remove: (subjectId) =>
    apiRequest(`/api/subjects/${subjectId}`, { method: "DELETE" }),
};

async function fetchProtectedBlob(path, { download = false } = {}) {
  const token = getStoredToken();
  const headers = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(
    `${API_BASE_URL}${path}?download=${download ? "true" : "false"}`,
    { headers }
  );

  if (!response.ok) {
    if (response.status === 401 && token && typeof unauthorizedHandler === "function") {
      unauthorizedHandler();
    }
    const data = await response.json().catch(() => null);
    throw new Error(extractErrorMessage(data, response.status));
  }

  return response.blob();
}

export const filesApi = {
  listBySubject: (subjectId) => apiRequest(`/api/subjects/${subjectId}/files`),
  uploadToSubject: async (subjectId, fileList) => {
    const formData = new FormData();
    for (const file of fileList) {
      formData.append("files", file);
    }

    const token = getStoredToken();
    const headers = {};
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    const response = await fetch(
      `${API_BASE_URL}/api/subjects/${subjectId}/files`,
      {
        method: "POST",
        headers,
        body: formData,
      }
    );

    const data = await response.json().catch(() => null);
    if (response.status === 401 && token && typeof unauthorizedHandler === "function") {
      unauthorizedHandler();
    }

    if (response.ok || response.status === 207 || (response.status === 400 && data?.results)) {
      return { statusCode: response.status, ...data };
    }

    const error = new Error(extractErrorMessage(data, response.status));
    error.status = response.status;
    error.data = data;
    throw error;
  },
  fetchContentBlob: (fileId, options) =>
    fetchProtectedBlob(`/api/files/${fileId}/content`, options),
  remove: (fileId) =>
    apiRequest(`/api/files/${fileId}`, { method: "DELETE" }),
};

export const pdfsApi = {
  list: () => apiRequest("/api/pdfs"),
  generateForSubject: (subjectId) =>
    apiRequest(`/api/subjects/${subjectId}/pdf/generate`, { method: "POST" }),
  fetchContentBlob: (pdfId, options) =>
    fetchProtectedBlob(`/api/pdfs/${pdfId}/content`, options),
};

export const sharesApi = {
  create: (payload) =>
    apiRequest("/api/shares", { method: "POST", body: payload }),
  listSent: ({ resourceType, resourceId } = {}) => {
    const params = new URLSearchParams();
    if (resourceType) params.set("resource_type", resourceType);
    if (resourceId) params.set("resource_id", resourceId);
    const qs = params.toString();
    return apiRequest(`/api/shares/sent${qs ? `?${qs}` : ""}`);
  },
  listReceived: () => apiRequest("/api/shares/received"),
  revoke: (shareId) =>
    apiRequest(`/api/shares/${shareId}`, { method: "DELETE" }),
};

export async function fetchHealth() {
  return apiRequest("/api/health", { token: null });
}

export { API_BASE_URL };
