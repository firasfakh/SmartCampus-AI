import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Building2,
  Download,
  Eye,
  FileText,
  RefreshCw,
  Search,
  X,
} from "lucide-react";

import { officialDocumentService } from "../../services/officialDocumentService";
import { catalogAdmin } from "../../services/catalogAdminService";

import type { PublicOfficialDocument } from "../../services/officialDocumentService";
import type {
  OfficialDocumentCategory,
  OfficialDocumentVersion,
} from "../../types";

interface InstitutionInfo {
  id: number;
  institution_name: string;
  institution_code?: string;
}

type PublicDocumentView = PublicOfficialDocument & {
  versions?: OfficialDocumentVersion[];
};

const CATEGORY_LABELS: Record<OfficialDocumentCategory, string> = {
  programs: "Programmes",
  admission_conditions: "Conditions d'admission",
  faq: "FAQ",
  procedures: "Procédures",
  brochures: "Brochures",
  institutional: "Institutionnel",
};

function formatDate(value?: string | null): string {
  if (!value) return "Date non disponible";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "Date non disponible";
  }

  return new Intl.DateTimeFormat("fr-FR", {
    day: "2-digit",
    month: "long",
    year: "numeric",
  }).format(date);
}

function formatFileSize(bytes?: number): string {
  if (!bytes || bytes <= 0) return "";

  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(0)} Ko`;
  }

  return `${(bytes / (1024 * 1024)).toFixed(1)} Mo`;
}

export default function PublicOfficialDocumentsPage() {
  const [documents, setDocuments] = useState<PublicDocumentView[]>([]);
  const [institutions, setInstitutions] = useState<InstitutionInfo[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [institutionFilter, setInstitutionFilter] = useState("all");

  const [selectedDocument, setSelectedDocument] =
    useState<PublicDocumentView | null>(null);

  const [downloadingId, setDownloadingId] = useState<string | null>(null);

  // Chargement des documents et des établissements
  async function loadDocuments() {
    try {
      setLoading(true);
      setError("");

      const [documentRows, institutionRows] = await Promise.all([
        officialDocumentService.listPublic(),
        catalogAdmin.institutions(),
      ]);

      setDocuments(documentRows as PublicDocumentView[]);
      setInstitutions(institutionRows);
    } catch (err) {
      console.error("Erreur chargement documents publics :", err);

      setError(
        "Impossible de charger les documents officiels. Veuillez réessayer.",
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadDocuments();
  }, []);

  // Recherche et filtres
  const filteredDocuments = useMemo(() => {
    const normalizedSearch = search.trim().toLowerCase();

    return documents.filter((document) => {
      const matchesSearch =
        !normalizedSearch ||
        document.title.toLowerCase().includes(normalizedSearch) ||
        (document.description ?? "").toLowerCase().includes(normalizedSearch);

      const matchesCategory =
        category === "all" || document.category === category;

      const matchesInstitution =
        institutionFilter === "all" ||
        String(document.institution_id) === institutionFilter;

      return matchesSearch && matchesCategory && matchesInstitution;
    });
  }, [documents, search, category, institutionFilter]);

  // Nom de l'établissement
  function getInstitutionName(institutionId: number): string {
    const institution = institutions.find((item) => item.id === institutionId);

    return institution?.institution_name ?? `Établissement ${institutionId}`;
  }

  // Consultation ou téléchargement d'une version précise
  async function handleVersionAction(
    document: PublicDocumentView,
    version: OfficialDocumentVersion,
    action: "view" | "download",
  ) {
    try {
      setDownloadingId(version.id);
      setError("");

      const result = await officialDocumentService.downloadPublicVersion(
        document.id,
        version.id,
      );

      const url = URL.createObjectURL(result.blob);

      if (action === "view") {
        const openedWindow = window.open(url, "_blank", "noopener,noreferrer");

        if (!openedWindow) {
          const link = window.document.createElement("a");
          link.href = url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.click();
        }

        window.setTimeout(() => URL.revokeObjectURL(url), 60000);
      } else {
        const link = window.document.createElement("a");

        link.href = url;
        link.download = result.filename || version.original_filename;

        window.document.body.appendChild(link);
        link.click();
        link.remove();

        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (err) {
      console.error("Erreur accès au document :", err);

      setError(
        action === "view"
          ? "Impossible d'ouvrir ce document."
          : "Le téléchargement du document a échoué.",
      );
    } finally {
      setDownloadingId(null);
    }
  }

  const categoryCount = new Set(documents.map((document) => document.category))
    .size;

  return (
    <div className="mx-auto w-full max-w-7xl space-y-6 px-4 py-8 sm:px-6 lg:px-8">
      {/* EN-TÊTE */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="mb-2 flex items-center gap-2 text-sm font-medium text-blue-700">
            <FileText size={18} />
            Ressources et informations
          </div>

          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Documents officiels
          </h1>

          <p className="mt-2 max-w-2xl text-sm text-slate-600 sm:text-base">
            Consultez et téléchargez les documents officiels publiés par l'IIT
            et l'ISB.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadDocuments()}
          disabled={loading}
          className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw size={16} className={loading ? "animate-spin" : ""} />
          Actualiser
        </button>
      </div>

      {/* STATISTIQUES */}
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <p className="text-sm text-slate-500">Documents disponibles</p>

          <p className="mt-2 text-3xl font-bold text-slate-900">
            {documents.length}
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <p className="text-sm text-slate-500">Catégories disponibles</p>

          <p className="mt-2 text-3xl font-bold text-slate-900">
            {categoryCount}
          </p>
        </div>
      </div>

      {/* RECHERCHE ET FILTRES */}
      <div className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm md:grid-cols-3">
        <div className="relative">
          <Search
            size={18}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400"
          />

          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Rechercher un document..."
            className="w-full rounded-lg border border-slate-300 py-2.5 pl-10 pr-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
          />
        </div>

        <select
          value={category}
          onChange={(event) => setCategory(event.target.value)}
          className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm outline-none focus:border-blue-500"
        >
          <option value="all">Toutes les catégories</option>

          {Object.entries(CATEGORY_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>

        <select
          value={institutionFilter}
          onChange={(event) => setInstitutionFilter(event.target.value)}
          className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm outline-none focus:border-blue-500"
        >
          <option value="all">Tous les établissements</option>

          {institutions.map((institution) => (
            <option key={institution.id} value={String(institution.id)}>
              {institution.institution_name}
            </option>
          ))}
        </select>
      </div>

      {/* MESSAGE D'ERREUR */}
      {error && (
        <div className="flex items-start gap-3 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle size={18} className="mt-0.5 shrink-0" />
          <p>{error}</p>
        </div>
      )}

      {/* CHARGEMENT */}
      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-12 text-center">
          <RefreshCw className="mx-auto animate-spin text-blue-600" size={28} />

          <p className="mt-3 text-sm text-slate-500">
            Chargement des documents officiels...
          </p>
        </div>
      ) : filteredDocuments.length === 0 ? (
        /* AUCUN DOCUMENT */
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <FileText className="mx-auto text-slate-400" size={36} />

          <h2 className="mt-4 text-lg font-semibold text-slate-800">
            Aucun document trouvé
          </h2>

          <p className="mt-2 text-sm text-slate-500">
            {documents.length === 0
              ? "Aucun document officiel n'est disponible pour le moment."
              : "Aucun document ne correspond à votre recherche."}
          </p>
        </div>
      ) : (
        /* LISTE DES DOCUMENTS */
        <>
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-slate-900">
              Documents ({filteredDocuments.length})
            </h2>
          </div>

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {filteredDocuments.map((document) => {
              const latestVersion = document.versions?.[0];

              return (
                <article
                  key={document.id}
                  className="flex flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:shadow-md"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="rounded-lg bg-blue-50 p-3 text-blue-700">
                      <FileText size={24} />
                    </div>

                    <span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700">
                      {CATEGORY_LABELS[document.category] ?? document.category}
                    </span>
                  </div>

                  <h2 className="mt-4 text-lg font-semibold text-slate-900">
                    {document.title}
                  </h2>

                  <p className="mt-2 min-h-12 line-clamp-3 text-sm leading-6 text-slate-600">
                    {document.description || "Aucune description disponible."}
                  </p>

                  <div className="mt-4 space-y-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                    <p className="flex items-center gap-2">
                      <Building2 size={14} className="shrink-0" />

                      <span>
                        Établissement :{" "}
                        {getInstitutionName(document.institution_id)}
                      </span>
                    </p>

                    <p>Publié le : {formatDate(document.published_at)}</p>

                    {latestVersion && (
                      <p>
                        Version {latestVersion.version_number}
                        {latestVersion.file_size_bytes
                          ? ` · ${formatFileSize(
                              latestVersion.file_size_bytes,
                            )}`
                          : ""}
                      </p>
                    )}
                  </div>

                  {/* BOUTONS */}
                  <div className="mt-5 grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedDocument(document)}
                      className="col-span-2 inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
                    >
                      <Eye size={16} />
                      Détails
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        if (latestVersion) {
                          void handleVersionAction(
                            document,
                            latestVersion,
                            "view",
                          );
                        }
                      }}
                      disabled={!latestVersion || downloadingId !== null}
                      className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Eye size={16} />
                      Consulter
                    </button>

                    <button
                      type="button"
                      onClick={() => {
                        if (latestVersion) {
                          void handleVersionAction(
                            document,
                            latestVersion,
                            "download",
                          );
                        }
                      }}
                      disabled={!latestVersion || downloadingId !== null}
                      className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Download size={16} />
                      Télécharger
                    </button>
                  </div>
                </article>
              );
            })}
          </div>
        </>
      )}

      {/* MODALE DÉTAILS */}
      {selectedDocument && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
          onClick={() => setSelectedDocument(null)}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="document-details-title"
            className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-6 shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            {/* EN-TÊTE MODALE */}
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <h2
                  id="document-details-title"
                  className="text-xl font-bold text-slate-900"
                >
                  Détails du document
                </h2>

                <p className="mt-1 text-sm text-slate-500">
                  {selectedDocument.title}
                </p>
              </div>

              <button
                type="button"
                onClick={() => setSelectedDocument(null)}
                aria-label="Fermer"
                className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X size={20} />
              </button>
            </div>

            {/* INFORMATIONS */}
            <div className="mt-5 grid gap-5 sm:grid-cols-2">
              <div>
                <p className="text-sm text-slate-500">Établissement</p>

                <p className="mt-1 font-semibold text-slate-800">
                  {getInstitutionName(selectedDocument.institution_id)}
                </p>
              </div>

              <div>
                <p className="text-sm text-slate-500">Catégorie</p>

                <p className="mt-1 font-semibold text-slate-800">
                  {CATEGORY_LABELS[selectedDocument.category]}
                </p>
              </div>

              <div>
                <p className="text-sm text-slate-500">Statut</p>

                <span className="mt-1 inline-flex rounded-full bg-green-50 px-3 py-1 text-xs font-semibold text-green-700">
                  Publié
                </span>
              </div>

              <div>
                <p className="text-sm text-slate-500">Date de publication</p>

                <p className="mt-1 font-semibold text-slate-800">
                  {formatDate(selectedDocument.published_at)}
                </p>
              </div>
            </div>

            {/* DESCRIPTION */}
            <div className="mt-6 border-t border-slate-100 pt-5">
              <h3 className="font-semibold text-slate-800">Description</h3>

              <p className="mt-2 text-sm leading-6 text-slate-600">
                {selectedDocument.description ||
                  "Aucune description disponible."}
              </p>
            </div>

            {/* HISTORIQUE DES VERSIONS */}
            <div className="mt-6 border-t border-slate-100 pt-5">
              <h3 className="mb-3 font-semibold text-slate-800">
                Historique des versions
              </h3>

              {selectedDocument.versions &&
              selectedDocument.versions.length > 0 ? (
                <div className="space-y-3">
                  {selectedDocument.versions.map((version) => (
                    <div
                      key={version.id}
                      className="flex flex-col gap-3 rounded-xl border border-slate-200 p-4 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <p className="break-all text-sm font-semibold text-slate-800">
                          Version {version.version_number} ·{" "}
                          {version.original_filename}
                        </p>

                        <p className="mt-1 text-xs text-slate-500">
                          {formatFileSize(version.file_size_bytes)}
                          {" · "}
                          {formatDate(version.uploaded_at)}
                        </p>
                      </div>

                      <div className="flex shrink-0 gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            void handleVersionAction(
                              selectedDocument,
                              version,
                              "view",
                            )
                          }
                          disabled={downloadingId !== null}
                          className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                        >
                          <Eye size={14} />
                          Consulter
                        </button>

                        <button
                          type="button"
                          onClick={() =>
                            void handleVersionAction(
                              selectedDocument,
                              version,
                              "download",
                            )
                          }
                          disabled={downloadingId !== null}
                          className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-2 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
                        >
                          <Download size={14} />
                          Télécharger
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="rounded-lg bg-slate-50 p-4 text-sm text-slate-500">
                  Aucune version disponible.
                </p>
              )}
            </div>

            {/* FERMETURE */}
            <button
              type="button"
              onClick={() => setSelectedDocument(null)}
              className="mt-6 w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800"
            >
              Fermer
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
