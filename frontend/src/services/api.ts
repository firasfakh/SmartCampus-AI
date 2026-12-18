// SmartCampus AI — Client HTTP centralisé.
//
// - Ajoute automatiquement le JWT (Authorization: Bearer) et le jeton visiteur (X-Visitor-Token).
// - Normalise les erreurs du backend en ApiError.
// - Si le JWT est refusé (401), il est supprimé et l'événement
//   `smartcampus:auth-expired` est émis.
// - Permet de télécharger les fichiers (PDF, images...) sous forme de Blob.

const BASE_URL = import.meta.env.VITE_API_URL || "http://localhost:8000/api/v1";

export const STORAGE_KEYS = {
  token: "smartcampus_token",
  visitorToken: "smartcampus_visitor_token",
} as const;

export const AUTH_EXPIRED_EVENT = "smartcampus:auth-expired";

export class ApiError extends Error {
  status: number;
  code?: string;
  details?: unknown;

  constructor(
    status: number,
    message: string,
    code?: string,
    details?: unknown,
  ) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
    this.name = "ApiError";
  }
}

export function storageGet(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function storageSet(key: string, value: string | null): void {
  try {
    if (value === null) {
      localStorage.removeItem(key);
    } else {
      localStorage.setItem(key, value);
    }
  } catch {
    // Stockage indisponible : on ignore.
  }
}

/**
 * Gestion centralisée des erreurs HTTP 401.
 */
function handleUnauthorized(
  response: Response,
  token: string | null,
  message: string,
): void {
  if (
    response.status === 401 &&
    token &&
    /token|compte/i.test(String(message))
  ) {
    storageSet(STORAGE_KEYS.token, null);
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  }
}

/**
 * Requête HTTP standard retournant du JSON.
 */
async function request<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  const token = storageGet(STORAGE_KEYS.token);
  const visitorToken = storageGet(STORAGE_KEYS.visitorToken);

  const headers = new Headers(options.headers || {});

  headers.set("Accept", "application/json");

  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  if (visitorToken) {
    headers.set("X-Visitor-Token", visitorToken);
  }

  const url = `${BASE_URL}${endpoint.startsWith("/") ? endpoint : `/${endpoint}`}`;

  let response: Response;

  try {
    response = await fetch(url, {
      ...options,
      headers,
    });
  } catch {
    throw new ApiError(
      0,
      "Impossible de joindre le serveur SmartCampus AI. Vérifiez que le backend est lancé.",
      "NETWORK_ERROR",
    );
  }

  if (response.status === 204) {
    return null as T;
  }

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const message =
      data?.error?.message ||
      data?.detail ||
      "Une erreur est survenue lors de la communication avec le serveur.";

    const code = data?.error?.code || `HTTP_${response.status}`;

    handleUnauthorized(response, token, String(message));

    throw new ApiError(response.status, message, code, data?.error?.details);
  }

  return data as T;
}

/**
 * Téléchargement sécurisé d'un fichier avec authentification.
 *
 * Retourne le Blob et le nom du fichier fourni par le backend.
 */
async function downloadFile(
  endpoint: string,
): Promise<{ blob: Blob; filename: string }> {
  const token = storageGet(STORAGE_KEYS.token);
  const visitorToken = storageGet(STORAGE_KEYS.visitorToken);

  const headers = new Headers();

  headers.set("Accept", "application/octet-stream");

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  if (visitorToken) {
    headers.set("X-Visitor-Token", visitorToken);
  }

  const url = `${BASE_URL}${endpoint.startsWith("/") ? endpoint : `/${endpoint}`}`;

  let response: Response;

  try {
    response = await fetch(url, {
      method: "GET",
      headers,
    });
  } catch {
    throw new ApiError(
      0,
      "Impossible de joindre le serveur SmartCampus AI.",
      "NETWORK_ERROR",
    );
  }

  if (!response.ok) {
    const data = await response.json().catch(() => ({}));

    const message =
      data?.error?.message ||
      data?.detail ||
      "Impossible de télécharger le document.";

    handleUnauthorized(response, token, String(message));

    throw new ApiError(
      response.status,
      message,
      data?.error?.code || `HTTP_${response.status}`,
      data?.error?.details,
    );
  }

  // Récupération du nom du fichier depuis Content-Disposition.
  const disposition = response.headers.get("Content-Disposition") || "";

  const encodedFilename = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];

  const normalFilename = disposition.match(/filename="?([^";]+)"?/i)?.[1];

  let filename = normalFilename || "document";

  if (encodedFilename) {
    try {
      filename = decodeURIComponent(encodedFilename);
    } catch {
      filename = normalFilename || "document";
    }
  }

  const blob = await response.blob();

  return {
    blob,
    filename,
  };
}

/**
 * Conversion des données en JSON.
 * Les FormData sont transmis directement.
 */
const jsonBody = (body: unknown) =>
  body instanceof FormData ? body : JSON.stringify(body ?? {});

/**
 * Client HTTP utilisé par les services de l'application.
 */
export const api = {
  get: <T>(endpoint: string, options?: RequestInit) =>
    request<T>(endpoint, {
      method: "GET",
      ...options,
    }),

  post: <T>(endpoint: string, body?: unknown, options?: RequestInit) =>
    request<T>(endpoint, {
      method: "POST",
      body: jsonBody(body),
      ...options,
    }),

  put: <T>(endpoint: string, body?: unknown, options?: RequestInit) =>
    request<T>(endpoint, {
      method: "PUT",
      body: jsonBody(body),
      ...options,
    }),

  patch: <T>(endpoint: string, body?: unknown, options?: RequestInit) =>
    request<T>(endpoint, {
      method: "PATCH",
      body: jsonBody(body),
      ...options,
    }),

  delete: <T>(endpoint: string, options?: RequestInit) =>
    request<T>(endpoint, {
      method: "DELETE",
      ...options,
    }),

  // Nouvelle méthode pour télécharger les documents.
  download: (endpoint: string) => downloadFile(endpoint),
};

/**
 * Message d'erreur lisible pour l'utilisateur.
 */
export function errorMessage(
  error: unknown,
  fallback = "Une erreur est survenue.",
): string {
  if (error instanceof ApiError) {
    return error.message;
  }

  if (error instanceof Error) {
    return error.message;
  }

  return fallback;
}

export interface HealthStatus {
  status: "healthy" | "degraded";
  database: "connected" | "disconnected";
  version: string;
}

/**
 * État réel du backend (route /health, hors préfixe /api/v1).
 */
export async function fetchHealth(): Promise<HealthStatus> {
  const origin = BASE_URL.replace(/\/api\/v\d+\/?$/, "");

  const response = await fetch(`${origin}/health`, {
    headers: {
      Accept: "application/json",
    },
  });

  if (!response.ok) {
    throw new ApiError(response.status, "Service indisponible.");
  }

  return response.json();
}
