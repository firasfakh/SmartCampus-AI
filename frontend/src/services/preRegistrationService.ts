import { api } from "./api";
import { PreRegistrationDossier, CandidateDocument } from "../types";

// ======================================================
// TYPES BACKEND
// ======================================================

interface BackendDocument {
  id: string;
  original_filename: string;
  mime_type?: string;
  file_size_bytes: number;
  uploaded_at: string;
  status: "pending" | "accepted" | "rejected";
  review_comment?: string | null;
  reviewed_at?: string | null;
  reviewed_by_user_id?: string | null;
}

interface BackendRequirement {
  required_document_type_id: string;
  code: string;
  label: string;
  description?: string | null;
  is_mandatory: boolean;
  allowed_mime_types: string[];
  max_file_size_mb: number;
  document: BackendDocument | null;
}

interface BackendDossier {
  id: string;
  candidate_id: string;
  program_id: number | string;
  document_requirement_set_id: string;
  status: string;
  submitted_at?: string | null;
  treatment_started_at?: string | null;
  decision_at?: string | null;
  decision_reason?: string | null;
  candidate_name?: string;
  candidate_email?: string;
  institution?: string;
  program_name?: string;
  documents?: BackendRequirement[];
  documents_uploaded_count?: number;
  documents_required_count?: number;
}

interface BackendManagementResponse {
  total: number;
  items: BackendDossier[];
}

interface BackendReviewResponse {
  message: string;
  document: BackendDocument & {
    id: string;
  };
  pre_registration_status: string;
}

// ======================================================
// TYPES FRONTEND
// ======================================================

export interface ManagementDocument {
  requiredDocumentTypeId: string;
  code: string;
  label: string;
  description?: string | null;
  isMandatory: boolean;
  allowedMimeTypes: string[];
  maxFileSizeMb: number;
  document: BackendDocument | null;
}

export interface ManagementDossier extends Omit<
  PreRegistrationDossier,
  "institution"
> {
  institution: string;
  documents: ManagementDocument[];
}

export type DocumentReviewStatus = "accepted" | "rejected";

// ======================================================
// MAPPING
// ======================================================

const documentTypeAliases: Record<string, CandidateDocument["documentType"]> = {
  cin: "cin",
  passport: "cin",
  bac_transcript: "bac_transcript",
  bac_diploma: "bac_diploma",
  higher_ed_transcripts: "higher_ed_transcripts",
  cv: "cv",
  motivation_letter: "motivation_letter",
};

function mapDocumentType(code: string): CandidateDocument["documentType"] {
  return documentTypeAliases[code.toLowerCase()] ?? "cv";
}

function mapDocumentStatus(
  status: BackendDocument["status"],
): CandidateDocument["status"] {
  if (status === "accepted") return "verified";
  if (status === "rejected") return "rejected";
  return "pending";
}

function mapDossierStatus(status: string): PreRegistrationDossier["status"] {
  const statuses: Record<string, PreRegistrationDossier["status"]> = {
    draft: "draft",
    submitted: "submitted",
    needs_info: "supplement_requested",
    under_review: "under_review",
    accepted: "accepted",
    rejected: "rejected",
  };

  return statuses[status] ?? "draft";
}

function mapDossier(data: BackendDossier): PreRegistrationDossier {
  return {
    id: data.id,
    candidateId: data.candidate_id,
    candidateName: data.candidate_name ?? "",
    candidateEmail: data.candidate_email ?? "",
    institution: data.institution === "ISB" ? "ISB" : "IIT",
    programId: String(data.program_id),
    programName: data.program_name ?? "",
    status: mapDossierStatus(data.status),
    submittedAt: data.submitted_at ?? undefined,
    reviewedAt: data.decision_at ?? data.treatment_started_at ?? undefined,
    reviewerNotes: data.decision_reason ?? undefined,
    personalInfoCompleted: false,
    academicInfoCompleted: false,
    documentsUploadedCount: data.documents_uploaded_count ?? 0,
    documentsRequiredCount: data.documents_required_count ?? 0,
  };
}

function mapCandidateDocument(
  requirement: BackendRequirement,
  candidateId: string,
): CandidateDocument | null {
  const document = requirement.document;

  if (!document) return null;

  return {
    id: document.id,
    candidateId,
    documentType: mapDocumentType(requirement.code),
    name: requirement.label,
    fileName: document.original_filename,
    fileSize: document.file_size_bytes,
    uploadedAt: document.uploaded_at,
    status: mapDocumentStatus(document.status),
    rejectionReason: document.review_comment ?? undefined,
  };
}

function mapManagementDossier(data: BackendDossier): ManagementDossier {
  const dossier = mapDossier(data);

  return {
    ...dossier,
    institution: data.institution ?? dossier.institution,
    documents: (data.documents ?? []).map((requirement) => ({
      requiredDocumentTypeId: requirement.required_document_type_id,
      code: requirement.code,
      label: requirement.label,
      description: requirement.description,
      isMandatory: requirement.is_mandatory,
      allowedMimeTypes: requirement.allowed_mime_types,
      maxFileSizeMb: requirement.max_file_size_mb,
      document: requirement.document,
    })),
  };
}

// ======================================================
// DOSSIER CANDIDAT
// ======================================================

async function getCurrentRawDossier(): Promise<BackendDossier> {
  const response = await api.get<BackendDossier>("/pre-registrations/current");

  if (!response?.id) {
    throw new Error("Aucun dossier de préinscription trouvé.");
  }

  return response;
}

// ======================================================
// SERVICE
// ======================================================

export const preRegistrationService = {
  // ----------------------------------------------------
  // Récupérer le dossier du candidat connecté
  // ----------------------------------------------------

  async getDossier(): Promise<PreRegistrationDossier> {
    const data = await getCurrentRawDossier();
    return mapDossier(data);
  },

  // ----------------------------------------------------
  // Modifier le dossier
  // ----------------------------------------------------

  async updateDossier(
    updates: Partial<PreRegistrationDossier>,
  ): Promise<PreRegistrationDossier> {
    const current = await getCurrentRawDossier();

    const payload: Record<string, unknown> = {};

    if (updates.programId !== undefined) {
      payload.program_id = Number(updates.programId);
    }

    await api.put(`/pre-registrations/${current.id}`, payload);

    return this.getDossier();
  },

  // ----------------------------------------------------
  // Soumettre le dossier
  // ----------------------------------------------------

  async submitDossier(): Promise<PreRegistrationDossier> {
    const current = await getCurrentRawDossier();

    await api.post(`/pre-registrations/${current.id}/submit`);

    return this.getDossier();
  },

  // ----------------------------------------------------
  // Liste des dossiers pour le responsable
  // ----------------------------------------------------

  async listAllDossiers(): Promise<PreRegistrationDossier[]> {
    const response = await api.get<BackendManagementResponse>(
      "/pre-registrations/management",
    );

    return (response.items ?? []).map(mapDossier);
  },

  // ----------------------------------------------------
  // Liste détaillée des dossiers pour le responsable
  // ----------------------------------------------------

  async listManagementDossiers(): Promise<ManagementDossier[]> {
    const response = await api.get<BackendManagementResponse>(
      "/pre-registrations/management",
    );

    return (response.items ?? []).map(mapManagementDossier);
  },

  // ----------------------------------------------------
  // Récupérer les documents du candidat
  // ----------------------------------------------------

  async getDocuments(): Promise<CandidateDocument[]> {
    const dossier = await getCurrentRawDossier();

    return (dossier.documents ?? [])
      .map((requirement) =>
        mapCandidateDocument(requirement, dossier.candidate_id),
      )
      .filter((document): document is CandidateDocument => document !== null);
  },

  // ----------------------------------------------------
  // Téléverser ou remplacer un document
  // ----------------------------------------------------

  async uploadDocument(
    type: CandidateDocument["documentType"],
    file: File,
  ): Promise<CandidateDocument> {
    const dossier = await getCurrentRawDossier();

    const requirement = (dossier.documents ?? []).find(
      (item) => mapDocumentType(item.code) === type,
    );

    if (!requirement) {
      throw new Error(
        `Le type de document "${type}" n'est pas requis pour ce dossier.`,
      );
    }

    const formData = new FormData();

    formData.append("pre_registration_id", dossier.id);

    formData.append(
      "required_document_type_id",
      requirement.required_document_type_id,
    );

    formData.append("file", file);

    await api.post("/documents/", formData);

    const updatedDocuments = await this.getDocuments();

    const uploadedDocument = updatedDocuments.find(
      (document) => document.documentType === type,
    );

    if (!uploadedDocument) {
      throw new Error(
        "Le document a été envoyé, mais sa récupération a échoué.",
      );
    }

    return uploadedDocument;
  },

  // ====================================================
  // NOUVELLES FONCTIONNALITÉS : RESPONSABLE ACADÉMIQUE
  // ====================================================

  // ----------------------------------------------------
  // Télécharger un document
  // ----------------------------------------------------

  async downloadDocument(documentId: string): Promise<void> {
    const result = await api.download(`/documents/${documentId}/download`);

    const objectUrl = URL.createObjectURL(result.blob);

    const link = document.createElement("a");

    link.href = objectUrl;
    link.download = result.filename;

    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    URL.revokeObjectURL(objectUrl);
  },

  // ----------------------------------------------------
  // Accepter ou refuser un document
  // ----------------------------------------------------

  async reviewDocument(
    documentId: string,
    reviewStatus: DocumentReviewStatus,
    comment?: string,
  ): Promise<BackendReviewResponse> {
    if (reviewStatus === "rejected" && !comment?.trim()) {
      throw new Error(
        "Un commentaire est obligatoire pour refuser un document.",
      );
    }

    const response = await api.patch<BackendReviewResponse>(
      `/documents/${documentId}/review`,
      {
        status: reviewStatus,
        comment: comment?.trim() || null,
      },
    );

    return response;
  },
};
