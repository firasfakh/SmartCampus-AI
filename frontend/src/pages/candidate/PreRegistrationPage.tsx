import React, { useState, useEffect, useCallback } from "react";
import { preRegistrationService } from "../../services/preRegistrationService";
import { PreRegistrationDossier, CandidateDocument } from "../../types";
import { useToast } from "../../context/ToastContext";
import {
  FileText,
  Upload,
  CheckCircle2,
  Send,
  AlertCircle,
  Loader2,
} from "lucide-react";

interface PreRegistrationPageProps {
  onNavigate: (page: string) => void;
}

const DOCUMENT_SLOTS: {
  type: CandidateDocument["documentType"];
  label: string;
  required: boolean;
}[] = [
  {
    type: "cin",
    label: "Carte d'Identité Nationale (CIN ou Passeport)",
    required: true,
  },
  {
    type: "bac_transcript",
    label: "Relevé de Notes Officiel du Baccalauréat",
    required: true,
  },
  {
    type: "bac_diploma",
    label: "Diplôme / Attestation de Réussite du Bac",
    required: true,
  },
  {
    type: "cv",
    label: "Curriculum Vitae (CV) Récent",
    required: true,
  },
];

const MAX_FILE_SIZE = 10 * 1024 * 1024;

export const PreRegistrationPage: React.FC<PreRegistrationPageProps> = ({
  onNavigate,
}) => {
  const { success, error } = useToast();

  const [dossier, setDossier] = useState<PreRegistrationDossier | null>(null);

  const [documents, setDocuments] = useState<CandidateDocument[]>([]);

  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const canEdit =
    dossier?.status === "draft" || dossier?.status === "supplement_requested";

  const isSubmitted =
    dossier?.status === "submitted" ||
    dossier?.status === "under_review" ||
    dossier?.status === "accepted" ||
    dossier?.status === "rejected";

  const loadDossier = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);

    try {
      const [dossierData, documentData] = await Promise.all([
        preRegistrationService.getDossier(),
        preRegistrationService.getDocuments(),
      ]);

      setDossier(dossierData);
      setDocuments(documentData);
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Impossible de récupérer votre dossier.";

      setLoadError(message);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadDossier();
  }, [loadDossier]);

  const handleFileUpload = async (
    type: CandidateDocument["documentType"],
    event: React.ChangeEvent<HTMLInputElement>,
  ) => {
    const input = event.currentTarget;
    const file = input.files?.[0];

    if (!file) return;

    if (!canEdit) {
      error(
        "Modification impossible",
        "Votre dossier ne permet pas actuellement le dépôt de documents.",
      );
      input.value = "";
      return;
    }

    const allowedTypes = ["application/pdf", "image/jpeg", "image/png"];

    if (!allowedTypes.includes(file.type)) {
      error(
        "Format non accepté",
        "Veuillez sélectionner un fichier PDF, JPG ou PNG.",
      );
      input.value = "";
      return;
    }

    if (file.size > MAX_FILE_SIZE) {
      error(
        "Fichier trop volumineux",
        "La taille maximale autorisée est de 10 Mo.",
      );
      input.value = "";
      return;
    }

    setIsUploading(type);

    try {
      await preRegistrationService.uploadDocument(type, file);

      // Recharge les données réelles depuis le backend.
      const updatedDocuments = await preRegistrationService.getDocuments();

      setDocuments(updatedDocuments);

      const updatedDossier = await preRegistrationService.getDossier();

      setDossier(updatedDossier);

      success(
        "Document téléversé",
        `${file.name} a été enregistré sur le serveur.`,
      );
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Impossible d'enregistrer le document.";

      error("Erreur de téléversement", message);
    } finally {
      setIsUploading(null);
      input.value = "";
    }
  };

  const handleSubmit = async () => {
    if (!dossier || dossier.status !== "draft") return;

    const missingDocuments = DOCUMENT_SLOTS.filter(
      (slot) =>
        slot.required &&
        !documents.some((doc) => doc.documentType === slot.type),
    );

    if (missingDocuments.length > 0) {
      error(
        "Dossier incomplet",
        "Veuillez déposer toutes les pièces justificatives obligatoires.",
      );
      return;
    }

    setIsSubmitting(true);

    try {
      const updated = await preRegistrationService.submitDossier();

      setDossier(updated);

      success(
        "Dossier soumis avec succès !",
        "Votre candidature est désormais en cours d'instruction.",
      );
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Impossible de soumettre le dossier.";

      error("Erreur de soumission", message);
    } finally {
      setIsSubmitting(false);
    }
  };

  const getStatusLabel = (status: PreRegistrationDossier["status"]) => {
    const labels: Record<PreRegistrationDossier["status"], string> = {
      draft: "Brouillon",
      submitted: "Soumis",
      under_review: "En cours de traitement",
      supplement_requested: "Complément demandé",
      accepted: "Accepté",
      rejected: "Refusé",
    };

    return labels[status];
  };

  const getStatusStyle = (status: PreRegistrationDossier["status"]) => {
    const styles: Record<PreRegistrationDossier["status"], string> = {
      draft: "bg-amber-100 text-amber-800",
      submitted: "bg-sky-100 text-sky-800",
      under_review: "bg-purple-100 text-purple-800",
      supplement_requested: "bg-orange-100 text-orange-800",
      accepted: "bg-emerald-100 text-emerald-800",
      rejected: "bg-red-100 text-red-800",
    };

    return styles[status];
  };

  // État de chargement
  if (isLoading) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center gap-3">
        <Loader2 className="w-8 h-8 animate-spin text-sky-600" />
        <p className="text-sm text-slate-600">Chargement de votre dossier...</p>
      </div>
    );
  }

  // État d'erreur
  if (loadError) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="bg-white rounded-2xl border border-red-200 p-8 max-w-lg w-full text-center space-y-4">
          <AlertCircle className="w-10 h-10 text-red-500 mx-auto" />

          <h2 className="text-lg font-bold text-slate-900">
            Impossible de charger votre dossier
          </h2>

          <p className="text-sm text-slate-600">{loadError}</p>

          <button
            onClick={loadDossier}
            className="px-5 py-2.5 rounded-lg bg-sky-600 text-white text-sm font-semibold hover:bg-sky-700"
          >
            Réessayer
          </button>
        </div>
      </div>
    );
  }

  // Aucun dossier disponible
  if (!dossier) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="bg-white rounded-2xl border border-slate-200 p-8 max-w-lg w-full text-center">
          <FileText className="w-10 h-10 text-slate-400 mx-auto mb-3" />

          <h2 className="text-lg font-bold text-slate-900">
            Aucun dossier disponible
          </h2>

          <p className="text-sm text-slate-600 mt-2">
            Aucun dossier de préinscription n'est associé à votre compte.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4 sm:px-6 lg:px-8">
      <div className="max-w-4xl mx-auto space-y-8">
        {/* En-tête */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 pb-6">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-sky-600 mb-1">
              <FileText className="w-4 h-4" />
              Dossier Administratif Numérique
            </div>

            <h1 className="text-3xl font-extrabold text-slate-900 tracking-tight">
              Préinscription Universitaire 2026-2027
            </h1>

            <p className="text-xs sm:text-sm text-slate-600 mt-2">
              Dossier N° <strong>{dossier.id}</strong>
              {" • "}
              Candidat : <strong>{dossier.candidateName}</strong>
            </p>

            <p className="text-xs text-slate-500 mt-1">
              {dossier.candidateEmail}
            </p>
          </div>

          <span
            className={`px-3 py-1.5 rounded-full text-xs font-bold uppercase tracking-wider ${getStatusStyle(
              dossier.status,
            )}`}
          >
            Statut : {getStatusLabel(dossier.status)}
          </span>
        </div>

        {/* Formation */}
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6">
          <div className="space-y-2">
            <span className="text-[10px] font-bold px-2 py-1 rounded bg-sky-100 text-sky-800">
              {dossier.institution} • Vœu principal
            </span>

            <h3 className="text-base font-bold text-slate-900">
              {dossier.programName || "Formation non renseignée"}
            </h3>

            <p className="text-xs text-slate-500">
              Campus de Sfax • Année Universitaire 2026-2027
            </p>
          </div>

          {dossier.status === "draft" && (
            <button
              onClick={() => onNavigate("programs")}
              className="mt-4 text-xs font-semibold text-slate-600 hover:text-slate-900 py-2 px-3 rounded-lg border border-slate-200 hover:bg-slate-50 transition"
            >
              Changer de filière
            </button>
          )}
        </div>

        {/* Documents */}
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-6">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Pièces justificatives obligatoires
            </h3>

            <p className="text-xs text-slate-500 mt-1">
              Formats acceptés : PDF, JPG, PNG. Taille maximale : 10 Mo par
              document.
            </p>

            <p className="text-xs text-slate-500 mt-2">
              Documents déposés : {documents.length} /{" "}
              {dossier.documentsRequiredCount}
            </p>
          </div>

          <div className="space-y-4">
            {DOCUMENT_SLOTS.map((slot) => {
              const uploadedDoc = documents.find(
                (doc) => doc.documentType === slot.type,
              );

              const isLoadingThis = isUploading === slot.type;

              return (
                <div
                  key={slot.type}
                  className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-xs font-bold text-slate-900">
                        {slot.label}
                      </span>

                      {slot.required && (
                        <span className="text-[10px] text-red-500 font-semibold">
                          * Requis
                        </span>
                      )}
                    </div>

                    {uploadedDoc ? (
                      <div className="text-[11px] text-emerald-700 font-medium flex items-center gap-1">
                        <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />

                        <span className="break-all">
                          {uploadedDoc.fileName} (
                          {(uploadedDoc.fileSize / 1024 / 1024).toFixed(2)} Mo)
                        </span>
                      </div>
                    ) : (
                      <p className="text-[11px] text-slate-400">
                        Aucun document téléversé.
                      </p>
                    )}

                    {uploadedDoc?.status === "rejected" && (
                      <p className="text-xs text-red-600">
                        Document refusé :{" "}
                        {uploadedDoc.rejectionReason ||
                          "Veuillez fournir un nouveau document."}
                      </p>
                    )}

                    {uploadedDoc?.status === "pending" && (
                      <p className="text-[11px] text-amber-600">
                        Document en attente de vérification.
                      </p>
                    )}

                    {uploadedDoc?.status === "verified" && (
                      <p className="text-[11px] text-emerald-600">
                        Document vérifié.
                      </p>
                    )}
                  </div>

                  {canEdit && (
                    <label
                      className={`px-3 py-2 rounded-lg text-xs font-semibold transition flex items-center gap-1.5 shrink-0 ${
                        uploadedDoc
                          ? "bg-slate-200 text-slate-700 hover:bg-slate-300"
                          : "bg-slate-900 text-white hover:bg-slate-800"
                      } ${
                        isLoadingThis
                          ? "opacity-50 cursor-not-allowed"
                          : "cursor-pointer"
                      }`}
                    >
                      {isLoadingThis ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Upload className="w-3.5 h-3.5" />
                      )}

                      <span>
                        {isLoadingThis
                          ? "Envoi..."
                          : uploadedDoc
                            ? "Remplacer"
                            : "Téléverser"}
                      </span>

                      <input
                        type="file"
                        accept=".pdf,.jpg,.jpeg,.png"
                        onChange={(event) => handleFileUpload(slot.type, event)}
                        className="hidden"
                        disabled={isLoadingThis || !canEdit}
                      />
                    </label>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Soumission */}
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <h4 className="text-sm font-bold text-slate-900">
              Soumission officielle du dossier
            </h4>

            <p className="text-xs text-slate-500">
              En soumettant votre dossier, vous certifiez l'exactitude des
              informations fournies.
            </p>
          </div>

          {dossier.status === "draft" ? (
            <button
              onClick={handleSubmit}
              disabled={isSubmitting}
              className="px-6 py-2.5 rounded-xl bg-gradient-to-r from-sky-600 to-teal-600 hover:from-sky-700 hover:to-teal-700 disabled:opacity-50 text-white font-bold text-xs shadow-md transition flex items-center justify-center gap-2 shrink-0"
            >
              {isSubmitting ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Send className="w-4 h-4" />
              )}

              <span>
                {isSubmitting ? "Traitement..." : "Soumettre ma candidature"}
              </span>
            </button>
          ) : (
            <div className="text-xs font-semibold text-slate-600 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />

              {isSubmitted ? "Dossier déjà déposé" : "Compléments demandés"}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
