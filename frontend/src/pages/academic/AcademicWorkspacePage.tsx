import React, { useState, useEffect } from "react";
import { useAuth } from "../../context/AuthContext";
import { candidateService } from "../../services/candidateService";
import {
  preRegistrationService,
  ManagementDossier,
  DocumentReviewStatus,
} from "../../services/preRegistrationService";
import { CandidateProfile, Institution } from "../../types";
import { useToast } from "../../context/ToastContext";

import {
  Cpu,
  TrendingUp,
  ShieldCheck,
  BookOpen,
  FileText,
  RefreshCw,
  Clock,
  CheckCircle2,
  AlertCircle,
  ChevronRight,
  Download,
  Check,
  X,
  Loader2,
  MessageSquare,
} from "lucide-react";

interface AcademicWorkspacePageProps {
  onNavigate: (page: string) => void;
  targetInstitution?: Institution;
}

function dossierStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    draft: "Brouillon",
    submitted: "Soumis",
    supplement_requested: "Informations demandées",
    under_review: "En cours d'examen",
    accepted: "Accepté",
    rejected: "Refusé",
  };

  return labels[status] ?? status;
}

function documentStatusLabel(status: string): string {
  const labels: Record<string, string> = {
    pending: "En attente",
    accepted: "Accepté",
    rejected: "Refusé",
  };

  return labels[status] ?? status;
}

function documentStatusClass(status: string): string {
  if (status === "accepted") {
    return "bg-emerald-50 text-emerald-700";
  }

  if (status === "rejected") {
    return "bg-red-50 text-red-700";
  }

  return "bg-amber-50 text-amber-700";
}

function dossierStatusClass(status: string): string {
  if (status === "accepted") {
    return "bg-emerald-50 text-emerald-700";
  }

  if (status === "rejected") {
    return "bg-red-50 text-red-700";
  }

  if (status === "needs_info" || status === "supplement_requested") {
    return "bg-orange-50 text-orange-700";
  }

  return "bg-sky-50 text-sky-700";
}

export const AcademicWorkspacePage: React.FC<AcademicWorkspacePageProps> = ({
  onNavigate,
  targetInstitution,
}) => {
  const { role } = useAuth();
  const { success } = useToast();

  const institution: Institution =
    targetInstitution || (role === "academic_isb" ? "ISB" : "IIT");

  // =====================================================
  // ESPACE PEDAGOGIQUE EXISTANT
  // =====================================================

  const [candidates, setCandidates] = useState<CandidateProfile[]>([]);
  const [selectedCandidate, setSelectedCandidate] =
    useState<CandidateProfile | null>(null);

  const [adjustedStatus, setAdjustedStatus] = useState("confirmed");
  const [reviewNotes, setReviewNotes] = useState("");

  // =====================================================
  // GESTION DES PREINSCRIPTIONS
  // =====================================================

  const [dossiers, setDossiers] = useState<ManagementDossier[]>([]);
  const [selectedDossierId, setSelectedDossierId] = useState<string | null>(
    null,
  );

  const [loadingDossiers, setLoadingDossiers] = useState(true);
  const [dossierError, setDossierError] = useState<string | null>(null);

  const [actionError, setActionError] = useState<string | null>(null);

  const [downloadingDocumentId, setDownloadingDocumentId] = useState<
    string | null
  >(null);

  const [reviewingDocumentId, setReviewingDocumentId] = useState<string | null>(
    null,
  );

  const [rejectingDocumentId, setRejectingDocumentId] = useState<string | null>(
    null,
  );

  const [rejectionComment, setRejectionComment] = useState("");

  const selectedDossier =
    dossiers.find((dossier) => dossier.id === selectedDossierId) ?? null;

  // =====================================================
  // CHARGEMENT DES CANDIDATS
  // =====================================================

  useEffect(() => {
    const loadCandidates = async () => {
      try {
        const list = await candidateService.listCandidatesForResponsible();

        const filtered = list.filter(
          (candidate) =>
            !candidate.targetInstitution ||
            candidate.targetInstitution === institution,
        );

        setCandidates(filtered);

        if (filtered.length > 0) {
          setSelectedCandidate(filtered[0]);
        } else {
          setSelectedCandidate(null);
        }
      } catch (error) {
        console.error("Erreur chargement candidats :", error);
      }
    };

    loadCandidates();
  }, [institution]);

  // =====================================================
  // CHARGEMENT DES DOSSIERS ADMINISTRATIFS
  // =====================================================

  const loadManagementDossiers = async () => {
    setLoadingDossiers(true);
    setDossierError(null);
    setActionError(null);

    try {
      const result = await preRegistrationService.listManagementDossiers();

      // Le backend applique déjà le filtrage par établissement.
      const filtered = result.filter(
        (dossier) => dossier.institution === institution,
      );

      setDossiers(filtered);

      setSelectedDossierId((currentId) => {
        if (currentId && filtered.some((item) => item.id === currentId)) {
          return currentId;
        }

        return filtered.length > 0 ? filtered[0].id : null;
      });
    } catch (error) {
      console.error("Erreur chargement préinscriptions :", error);

      setDossierError(
        error instanceof Error
          ? error.message
          : "Impossible de charger les dossiers.",
      );
    } finally {
      setLoadingDossiers(false);
    }
  };

  useEffect(() => {
    loadManagementDossiers();
  }, [institution]);

  // =====================================================
  // VALIDATION DE LA RECOMMANDATION PEDAGOGIQUE
  // =====================================================

  const handleConfirmRecommendation = () => {
    if (!selectedCandidate) return;

    success(
      "Recommandation Validée",
      `L'orientation pour ${selectedCandidate.firstName} ${selectedCandidate.lastName} a été confirmée avec succès.`,
    );
  };

  // =====================================================
  // TELECHARGEMENT D'UN DOCUMENT
  // =====================================================

  const handleDownloadDocument = async (documentId: string) => {
    setDownloadingDocumentId(documentId);
    setActionError(null);

    try {
      await preRegistrationService.downloadDocument(documentId);

      success("Téléchargement terminé", "Le document a été téléchargé.");
    } catch (error) {
      console.error("Erreur téléchargement :", error);

      setActionError(
        error instanceof Error
          ? error.message
          : "Impossible de télécharger le document.",
      );
    } finally {
      setDownloadingDocumentId(null);
    }
  };

  // =====================================================
  // ACCEPTER OU REFUSER UN DOCUMENT
  // =====================================================

  const handleReviewDocument = async (
    documentId: string,
    reviewStatus: DocumentReviewStatus,
    comment?: string,
  ) => {
    if (reviewStatus === "rejected" && !comment?.trim()) {
      setActionError("Veuillez saisir un commentaire pour justifier le refus.");
      return;
    }

    setReviewingDocumentId(documentId);
    setActionError(null);

    try {
      const response = await preRegistrationService.reviewDocument(
        documentId,
        reviewStatus,
        comment,
      );

      success(
        reviewStatus === "accepted" ? "Document accepté" : "Document refusé",
        response.message,
      );

      setRejectingDocumentId(null);
      setRejectionComment("");

      await loadManagementDossiers();
    } catch (error) {
      console.error("Erreur validation document :", error);

      setActionError(
        error instanceof Error
          ? error.message
          : "Impossible de traiter ce document.",
      );
    } finally {
      setReviewingDocumentId(null);
    }
  };

  const canReviewDossier =
    selectedDossier !== null &&
    ["submitted", "under_review", "supplement_requested"].includes(
      selectedDossier.status,
    );

  // =====================================================
  // AFFICHAGE
  // =====================================================

  return (
    <div className="min-h-screen bg-slate-50 py-8 px-4 sm:px-6 lg:px-8">
      <div className="max-w-7xl mx-auto space-y-8">
        {/* ================================================= */}
        {/* HEADER */}
        {/* ================================================= */}

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 pb-4">
          <div>
            <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-navy-800 mb-1">
              {institution === "IIT" ? (
                <Cpu className="w-4 h-4 text-sky-600" />
              ) : (
                <TrendingUp className="w-4 h-4 text-teal-600" />
              )}

              <span>Espace Responsable Académique • Pôle {institution}</span>
            </div>

            <h1 className="text-2xl font-extrabold text-navy-900">
              Validation des Orientations & Suivi Pédagogique
            </h1>

            <p className="text-xs text-slate-500 mt-0.5">
              Examen des profils qualifiés par l'IA et confirmation des
              orientations officielles pour l' <strong>{institution}</strong>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => onNavigate("catalog-management")}
              className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-xs font-bold shadow-sm transition"
            >
              <BookOpen className="w-4 h-4 text-sky-300" />
              Gérer le catalogue {institution}
            </button>

            <span
              className={`px-3 py-1.5 rounded-full text-xs font-bold ${
                institution === "IIT"
                  ? "bg-sky-100 text-sky-800"
                  : "bg-teal-100 text-teal-800"
              }`}
            >
              {candidates.length} candidat
              {candidates.length > 1 ? "s" : ""} orienté
              {candidates.length > 1 ? "s" : ""}
            </span>
          </div>
        </div>

        {/* ================================================= */}
        {/* ESPACE PEDAGOGIQUE EXISTANT */}
        {/* ================================================= */}

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* LISTE DES CANDIDATS */}

          <div className="bg-white rounded-2xl border border-slate-200 shadow-xs p-4 space-y-3">
            <h3 className="text-xs font-bold uppercase text-slate-400 px-2">
              Candidats {institution}
            </h3>

            <div className="space-y-2">
              {candidates.map((candidate) => {
                const isSelected = selectedCandidate?.id === candidate.id;

                return (
                  <button
                    key={candidate.id}
                    onClick={() => setSelectedCandidate(candidate)}
                    className={`w-full text-left p-3.5 rounded-xl border transition flex items-center justify-between ${
                      isSelected
                        ? "bg-slate-100 border-navy-900 font-bold text-navy-950 shadow-xs"
                        : "border-slate-200 text-slate-700 hover:bg-slate-50"
                    }`}
                  >
                    <div>
                      <p className="text-xs font-bold">
                        {candidate.firstName} {candidate.lastName}
                      </p>

                      <p className="text-[11px] text-slate-500">
                        Bac {candidate.bacSection || "Scientifique"} •{" "}
                        {candidate.bacAverage || 15}/20
                      </p>
                    </div>

                    <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-50 text-emerald-700">
                      Affinité 94%
                    </span>
                  </button>
                );
              })}

              {candidates.length === 0 && (
                <p className="text-xs text-slate-400 text-center py-5">
                  Aucun candidat orienté pour le moment.
                </p>
              )}
            </div>
          </div>

          {/* DETAIL CANDIDAT */}

          {selectedCandidate ? (
            <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 shadow-xs p-6 sm:p-8 space-y-6">
              <div className="flex items-start justify-between border-b border-slate-100 pb-4">
                <div>
                  <span className="text-[10px] uppercase font-bold text-sky-700 bg-sky-50 px-2 py-0.5 rounded">
                    Dossier Candidat Qualifié
                  </span>

                  <h2 className="text-xl font-bold text-navy-900 mt-1">
                    {selectedCandidate.firstName} {selectedCandidate.lastName}
                  </h2>

                  <p className="text-xs text-slate-500">
                    {selectedCandidate.email} • {selectedCandidate.phone} •{" "}
                    {selectedCandidate.governorate}
                  </p>
                </div>

                <div className="text-right">
                  <span className="text-xs font-bold text-slate-500 block">
                    Bac {selectedCandidate.bacSection}
                  </span>

                  <span className="text-base font-extrabold text-navy-900">
                    Moyenne : {selectedCandidate.bacAverage}/20
                  </span>
                </div>
              </div>

              {/* RECOMMANDATION IA */}

              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                <div className="flex items-center justify-between">
                  <h4 className="text-xs font-bold text-navy-900 flex items-center gap-1.5 uppercase">
                    <ShieldCheck className="w-4 h-4 text-teal-600" />
                    Orientation Recommandée par SmartCampus AI
                  </h4>

                  <span className="text-xs font-extrabold text-emerald-600 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200">
                    Score de compatibilité : 94%
                  </span>
                </div>

                <p className="text-xs text-slate-700 font-semibold">
                  Filière visée :{" "}
                  {institution === "IIT"
                    ? "Cycle Ingénieur en Génie Informatique (EUR-ACE)"
                    : "Licence Finance & FinTech"}
                </p>

                <p className="text-xs text-slate-500 leading-relaxed">
                  Motifs du système : Baccalauréat Mathématiques obtenu avec
                  mention. Résultats solides en mathématiques et algorithmique.
                  Test QCM technique réussi avec 85% de bonnes réponses.
                </p>
              </div>

              {/* OBJECTIFS CANDIDAT */}

              <div>
                <h4 className="text-xs font-bold uppercase text-slate-400 mb-1">
                  Objectifs & Projet du Candidat
                </h4>

                <p className="text-xs text-slate-700 bg-slate-50 p-3 rounded-lg border border-slate-100 italic">
                  "{selectedCandidate.careerGoals}"
                </p>
              </div>

              {/* DECISION PEDAGOGIQUE */}

              <div className="pt-4 border-t border-slate-100 space-y-4">
                <h4 className="text-xs font-bold uppercase text-navy-900">
                  Décision du Responsable Pédagogique
                </h4>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                  <div>
                    <label className="block text-slate-600 font-semibold mb-1">
                      Avis de la Commission
                    </label>

                    <select
                      value={adjustedStatus}
                      onChange={(event) =>
                        setAdjustedStatus(event.target.value)
                      }
                      className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900"
                    >
                      <option value="confirmed">
                        Confirmer la recommandation IA (Favorable)
                      </option>

                      <option value="adjusted">
                        Réorienter vers une filière alternative
                      </option>

                      <option value="supplement_needed">
                        Demander un complément de notes
                      </option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-slate-600 font-semibold mb-1">
                      Observations du jury
                    </label>

                    <input
                      type="text"
                      placeholder="Commentaire officiel pour le dossier..."
                      value={reviewNotes}
                      onChange={(event) => setReviewNotes(event.target.value)}
                      className="w-full p-2.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-900"
                    />
                  </div>
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    onClick={handleConfirmRecommendation}
                    className="px-6 py-2.5 rounded-xl bg-navy-900 hover:bg-navy-800 text-white font-bold text-xs shadow-xs transition"
                  >
                    Enregistrer la Délibération
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-8 flex items-center justify-center">
              <p className="text-sm text-slate-400">
                Sélectionne un candidat pour consulter son profil pédagogique.
              </p>
            </div>
          )}
        </div>

        {/* ================================================= */}
        {/* GESTION DES PREINSCRIPTIONS */}
        {/* ================================================= */}

        <section className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
          {/* EN-TETE */}

          <div className="p-5 sm:p-6 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <FileText className="w-5 h-5 text-sky-700" />

                <h2 className="text-lg font-extrabold text-navy-900">
                  Gestion des préinscriptions
                </h2>
              </div>

              <p className="text-xs text-slate-500 mt-1">
                Consultation et validation des dossiers administratifs soumis au
                pôle {institution}.
              </p>
            </div>

            <div className="flex items-center gap-3">
              <span className="text-xs font-bold text-slate-500">
                {dossiers.length} dossier(s)
              </span>

              <button
                onClick={loadManagementDossiers}
                disabled={loadingDossiers}
                className="inline-flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-200 text-xs font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <RefreshCw
                  className={`w-4 h-4 ${loadingDossiers ? "animate-spin" : ""}`}
                />
                Actualiser
              </button>
            </div>
          </div>

          {/* CONTENU */}

          <div className="p-5 sm:p-6">
            {loadingDossiers ? (
              <div className="flex items-center justify-center gap-3 py-12 text-sm text-slate-500">
                <RefreshCw className="w-5 h-5 animate-spin" />
                Chargement des dossiers...
              </div>
            ) : dossierError ? (
              <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
                <div className="flex items-center gap-2 font-bold">
                  <AlertCircle className="w-5 h-5" />
                  Erreur de chargement
                </div>

                <p className="mt-2">{dossierError}</p>

                <button
                  onClick={loadManagementDossiers}
                  className="mt-3 underline font-semibold"
                >
                  Réessayer
                </button>
              </div>
            ) : dossiers.length === 0 ? (
              <div className="text-center py-12">
                <FileText className="w-10 h-10 text-slate-300 mx-auto mb-3" />

                <h3 className="text-sm font-bold text-slate-700">
                  Aucun dossier soumis
                </h3>

                <p className="text-xs text-slate-400 mt-1">
                  Les dossiers de préinscription du pôle {institution}{" "}
                  apparaîtront ici après leur soumission.
                </p>
              </div>
            ) : (
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                {/* ========================================= */}
                {/* LISTE DES DOSSIERS */}
                {/* ========================================= */}

                <div className="space-y-2">
                  {dossiers.map((dossier) => {
                    const selected = selectedDossierId === dossier.id;

                    return (
                      <button
                        key={dossier.id}
                        onClick={() => {
                          setSelectedDossierId(dossier.id);
                          setActionError(null);
                          setRejectingDocumentId(null);
                          setRejectionComment("");
                        }}
                        className={`w-full text-left p-4 rounded-xl border transition ${
                          selected
                            ? "border-sky-700 bg-sky-50"
                            : "border-slate-200 hover:bg-slate-50"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <p className="text-sm font-bold text-slate-900">
                              {dossier.candidateName || "Candidat"}
                            </p>

                            <p className="text-xs text-slate-500 mt-1">
                              {dossier.candidateEmail}
                            </p>
                          </div>

                          <ChevronRight className="w-4 h-4 text-slate-400 shrink-0" />
                        </div>

                        <div className="mt-3 flex items-center justify-between gap-2">
                          <span className="text-[11px] text-slate-500">
                            {dossier.documentsUploadedCount}/
                            {dossier.documentsRequiredCount} documents
                          </span>

                          <span
                            className={`text-[10px] font-bold px-2 py-1 rounded-full ${dossierStatusClass(
                              dossier.status,
                            )}`}
                          >
                            {dossierStatusLabel(dossier.status)}
                          </span>
                        </div>
                      </button>
                    );
                  })}
                </div>

                {/* ========================================= */}
                {/* DETAIL DU DOSSIER */}
                {/* ========================================= */}

                <div className="lg:col-span-2">
                  {selectedDossier ? (
                    <div className="border border-slate-200 rounded-xl overflow-hidden">
                      {/* INFORMATIONS CANDIDAT */}

                      <div className="p-5 bg-slate-50 border-b border-slate-200">
                        <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-3">
                          <div>
                            <h3 className="text-lg font-extrabold text-navy-900">
                              {selectedDossier.candidateName}
                            </h3>

                            <p className="text-xs text-slate-500 mt-1">
                              {selectedDossier.candidateEmail}
                            </p>

                            <p className="text-xs text-slate-600 mt-2">
                              Formation :{" "}
                              <strong>{selectedDossier.programName}</strong>
                            </p>

                            <p className="text-xs text-slate-600">
                              Établissement :{" "}
                              <strong>{selectedDossier.institution}</strong>
                            </p>
                          </div>

                          <span
                            className={`self-start text-xs font-bold px-3 py-1.5 rounded-full ${dossierStatusClass(
                              selectedDossier.status,
                            )}`}
                          >
                            {dossierStatusLabel(selectedDossier.status)}
                          </span>
                        </div>

                        <p className="text-[11px] text-slate-400 mt-3 break-all">
                          Référence : {selectedDossier.id}
                        </p>
                      </div>

                      {/* DOCUMENTS */}

                      <div className="p-5 space-y-4">
                        <div className="flex items-center justify-between">
                          <h4 className="text-sm font-bold text-slate-800">
                            Documents du candidat
                          </h4>

                          <span className="text-xs text-slate-500">
                            {selectedDossier.documentsUploadedCount}/
                            {selectedDossier.documentsRequiredCount}{" "}
                            obligatoires
                          </span>
                        </div>

                        {/* ERREUR D'ACTION */}

                        {actionError && (
                          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs text-red-700 flex items-start gap-2">
                            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                            <p>{actionError}</p>
                          </div>
                        )}

                        {/* MESSAGE SELON L'ETAT DU DOSSIER */}

                        {!canReviewDossier && (
                          <div className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs text-slate-600">
                            La validation des documents n'est pas disponible
                            pour ce dossier dans son état actuel.
                          </div>
                        )}

                        {selectedDossier.documents.map((item) => {
                          const document = item.document;
                          const isRejecting =
                            rejectingDocumentId === document?.id;

                          const isDownloading =
                            downloadingDocumentId === document?.id;

                          const isReviewing =
                            reviewingDocumentId === document?.id;

                          const canReviewDocument =
                            canReviewDossier && document?.status === "pending";

                          return (
                            <div
                              key={item.requiredDocumentTypeId}
                              className="p-4 rounded-xl border border-slate-200 space-y-3"
                            >
                              {/* NOM ET STATUT */}

                              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                                <div>
                                  <p className="text-xs font-bold text-slate-800">
                                    {item.label}

                                    {item.isMandatory && (
                                      <span className="text-red-500 ml-1">
                                        *
                                      </span>
                                    )}
                                  </p>

                                  {document ? (
                                    <p className="text-xs text-slate-500 mt-1">
                                      {document.original_filename}
                                    </p>
                                  ) : (
                                    <p className="text-xs text-slate-400 mt-1">
                                      Document non déposé
                                    </p>
                                  )}
                                </div>

                                {document ? (
                                  <span
                                    className={`self-start text-[10px] font-bold px-2 py-1 rounded-full ${documentStatusClass(
                                      document.status,
                                    )}`}
                                  >
                                    {documentStatusLabel(document.status)}
                                  </span>
                                ) : (
                                  <span className="self-start text-[10px] font-bold px-2 py-1 rounded-full bg-slate-100 text-slate-500">
                                    Manquant
                                  </span>
                                )}
                              </div>

                              {/* COMMENTAIRE DE REFUS */}

                              {document?.review_comment && (
                                <div className="rounded-lg bg-red-50 border border-red-100 p-3">
                                  <p className="text-xs font-bold text-red-700 flex items-center gap-1">
                                    <MessageSquare className="w-3.5 h-3.5" />
                                    Commentaire du responsable
                                  </p>

                                  <p className="text-xs text-red-600 mt-1">
                                    {document.review_comment}
                                  </p>
                                </div>
                              )}

                              {/* ACTIONS */}

                              {document && (
                                <div className="flex flex-wrap items-center gap-2 pt-1">
                                  {/* TELECHARGER */}

                                  <button
                                    onClick={() =>
                                      handleDownloadDocument(document.id)
                                    }
                                    disabled={
                                      isDownloading ||
                                      downloadingDocumentId !== null ||
                                      reviewingDocumentId !== null
                                    }
                                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 bg-white text-slate-700 text-xs font-semibold hover:bg-slate-50 disabled:opacity-50"
                                  >
                                    {isDownloading ? (
                                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                    ) : (
                                      <Download className="w-3.5 h-3.5" />
                                    )}
                                    Télécharger
                                  </button>

                                  {/* ACCEPTER */}

                                  {canReviewDocument && (
                                    <button
                                      onClick={() =>
                                        handleReviewDocument(
                                          document.id,
                                          "accepted",
                                        )
                                      }
                                      disabled={
                                        reviewingDocumentId !== null ||
                                        downloadingDocumentId !== null
                                      }
                                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-600 text-white text-xs font-semibold hover:bg-emerald-700 disabled:opacity-50"
                                    >
                                      {isReviewing ? (
                                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                      ) : (
                                        <Check className="w-3.5 h-3.5" />
                                      )}
                                      Accepter
                                    </button>
                                  )}

                                  {/* REFUSER */}

                                  {canReviewDocument && (
                                    <button
                                      onClick={() => {
                                        setRejectingDocumentId(
                                          isRejecting ? null : document.id,
                                        );
                                        setRejectionComment("");
                                        setActionError(null);
                                      }}
                                      disabled={
                                        reviewingDocumentId !== null ||
                                        downloadingDocumentId !== null
                                      }
                                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-red-600 text-white text-xs font-semibold hover:bg-red-700 disabled:opacity-50"
                                    >
                                      <X className="w-3.5 h-3.5" />
                                      Refuser
                                    </button>
                                  )}
                                </div>
                              )}

                              {/* FORMULAIRE DE REFUS */}

                              {isRejecting && document && (
                                <div className="rounded-lg border border-red-200 bg-red-50 p-3 space-y-3">
                                  <div>
                                    <label className="block text-xs font-bold text-red-800 mb-1">
                                      Motif du refus *
                                    </label>

                                    <textarea
                                      value={rejectionComment}
                                      onChange={(event) =>
                                        setRejectionComment(event.target.value)
                                      }
                                      rows={3}
                                      maxLength={2000}
                                      placeholder="Exemple : Le document est illisible. Merci de déposer une copie plus claire."
                                      className="w-full rounded-lg border border-red-200 bg-white p-3 text-xs text-slate-800 outline-none focus:ring-2 focus:ring-red-200 resize-y"
                                    />

                                    <p className="text-[10px] text-red-500 mt-1">
                                      Un commentaire est obligatoire pour
                                      refuser ce document.
                                    </p>
                                  </div>

                                  <div className="flex flex-wrap justify-end gap-2">
                                    <button
                                      onClick={() => {
                                        setRejectingDocumentId(null);
                                        setRejectionComment("");
                                        setActionError(null);
                                      }}
                                      disabled={isReviewing}
                                      className="px-3 py-2 rounded-lg border border-slate-200 bg-white text-slate-600 text-xs font-semibold hover:bg-slate-50"
                                    >
                                      Annuler
                                    </button>

                                    <button
                                      onClick={() =>
                                        handleReviewDocument(
                                          document.id,
                                          "rejected",
                                          rejectionComment,
                                        )
                                      }
                                      disabled={
                                        !rejectionComment.trim() ||
                                        reviewingDocumentId !== null
                                      }
                                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-red-600 text-white text-xs font-semibold hover:bg-red-700 disabled:opacity-50"
                                    >
                                      {isReviewing ? (
                                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                                      ) : (
                                        <X className="w-3.5 h-3.5" />
                                      )}
                                      Confirmer le refus
                                    </button>
                                  </div>
                                </div>
                              )}
                            </div>
                          );
                        })}

                        {/* DATE DE SOUMISSION */}

                        <div className="pt-2 flex items-center gap-2 text-xs text-slate-500">
                          <Clock className="w-4 h-4" />
                          Soumis le :{" "}
                          {selectedDossier.submittedAt
                            ? new Date(
                                selectedDossier.submittedAt,
                              ).toLocaleString("fr-FR")
                            : "Date non disponible"}
                        </div>

                        {/* INFORMATION */}

                        <div className="rounded-lg bg-sky-50 border border-sky-100 p-3 text-xs text-sky-800">
                          <CheckCircle2 className="w-4 h-4 inline mr-1" />
                          Les décisions sont enregistrées dans la base de
                          données. En cas de refus, le candidat devra remplacer
                          le document concerné.
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="h-full min-h-48 flex items-center justify-center text-sm text-slate-400 border border-dashed border-slate-200 rounded-xl">
                      Sélectionne un dossier pour consulter ses détails.
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
};
