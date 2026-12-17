import { api } from "./api";
import type {
  OfficialDocumentExtractedPage,
  OfficialDocumentExtractionMethod,
  OfficialDocumentExtractionStatus,
  OfficialDocumentTextExtraction,
} from "../types";

export type {
  OfficialDocumentExtractedPage,
  OfficialDocumentExtractionMethod,
  OfficialDocumentExtractionStatus,
  OfficialDocumentTextExtraction,
};

// Les valeurs doivent correspondre exactement aux enums du backend.
export type OfficialDocumentCategory =
  | "programs"
  | "admission_conditions"
  | "faq"
  | "procedures"
  | "brochures"
  | "institutional";

export type OfficialDocumentStatus = "draft" | "published" | "archived";

export interface OfficialDocumentVersion {
  id: string;
  document_id: string;
  version_number: number;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  checksum_sha256: string | null;
  uploaded_by_user_id: string;
  uploaded_at: string;
}

export interface OfficialDocument {
  id: string;
  title: string;
  description: string | null;
  category: OfficialDocumentCategory;
  status: OfficialDocumentStatus;
  institution_id: number;
  program_id: number | null;
  created_by_user_id: string;
  updated_by_user_id: string | null;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  versions: OfficialDocumentVersion[];
}

export interface PublicOfficialDocument {
  id: string;
  title: string;
  description: string | null;
  category: OfficialDocumentCategory;
  institution_id: number;
  program_id: number | null;
  published_at: string | null;
  versions: OfficialDocumentVersion[];
}

export interface OfficialDocumentCreate {
  title: string;
  description?: string | null;
  category: OfficialDocumentCategory;
  institution_id: number;
  program_id?: number | null;
}

export interface OfficialDocumentUpdate {
  title?: string;
  description?: string | null;
  category?: OfficialDocumentCategory;
  program_id?: number | null;
}

export interface OfficialDocumentFilters {
  institution_id?: number;
}

const BASE = "/official-documents";

export const officialDocumentService = {
  /** Liste des documents accessibles en gestion pour l'utilisateur connecté. */
  listManaged: (filters: OfficialDocumentFilters = {}) => {
    const params = new URLSearchParams();

    if (filters.institution_id !== undefined) {
      params.set("institution_id", String(filters.institution_id));
    }

    const query = params.toString();
    return api.get<OfficialDocument[]>(
      `${BASE}/manage${query ? `?${query}` : ""}`,
    );
  },

  /** Liste publique des documents publiés. */
  listPublic: (
    filters: {
      institution_id?: number;
      category?: OfficialDocumentCategory;
      program_id?: number;
    } = {},
  ) => {
    const params = new URLSearchParams();

    if (filters.institution_id !== undefined) {
      params.set("institution_id", String(filters.institution_id));
    }
    if (filters.category) params.set("category", filters.category);
    if (filters.program_id !== undefined) {
      params.set("program_id", String(filters.program_id));
    }

    const query = params.toString();
    return api.get<PublicOfficialDocument[]>(
      `${BASE}/${query ? `?${query}` : ""}`,
    );
  },

  getManaged: (documentId: string) =>
    api.get<OfficialDocument>(`${BASE}/${documentId}`),

  getPublic: (documentId: string) =>
    api.get<PublicOfficialDocument>(`${BASE}/public/${documentId}`),

  create: (data: OfficialDocumentCreate) =>
    api.post<OfficialDocument>(`${BASE}/`, data),

  update: (documentId: string, data: OfficialDocumentUpdate) =>
    api.patch<OfficialDocument>(`${BASE}/${documentId}`, data),

  /** Envoi d'une nouvelle version du fichier. */
  uploadVersion: (documentId: string, file: File) => {
    const formData = new FormData();
    formData.append("file", file);

    return api.post<OfficialDocumentVersion>(
      `${BASE}/${documentId}/versions`,
      formData,
    );
  },

  publish: (documentId: string) =>
    api.post<OfficialDocument>(`${BASE}/${documentId}/publish`),

  archive: (documentId: string) =>
    api.post<OfficialDocument>(`${BASE}/${documentId}/archive`),

  delete: (documentId: string) => api.delete<void>(`${BASE}/${documentId}`),

  downloadManagedVersion: (documentId: string, versionId: string) =>
    api.download(`${BASE}/${documentId}/versions/${versionId}/download`),

  downloadPublicVersion: (documentId: string, versionId: string) =>
    api.download(`${BASE}/public/${documentId}/versions/${versionId}/download`),

  /** Extraction du texte d'une version PDF, DOCX, PNG ou JPEG (SA-44 Lot 2). */
  extractVersionText: (
    documentId: string,
    versionId: string,
    languages?: string,
  ) => {
    const query = languages
      ? `?languages=${encodeURIComponent(languages)}`
      : "";
    return api.post<OfficialDocumentTextExtraction>(
      `${BASE}/${documentId}/versions/${versionId}/extract${query}`,
    );
  },
};
