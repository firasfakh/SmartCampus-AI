import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Archive,
  BookOpen,
  Download,
  Edit3,
  Eye,
  FileSearch,
  FileText,
  Filter,
  Plus,
  RefreshCw,
  Search,
  Send,
  Trash2,
  Upload,
} from "lucide-react";

import { useAuth } from "../../context/AuthContext";
import { useToast } from "../../context/ToastContext";
import { ApiError, errorMessage } from "../../services/api";

import {
  Badge,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  ErrorState,
  Field,
  LoadingState,
  Modal,
  PageHeader,
  inputClass,
} from "../../components/ui";
import { DocumentTextExtractionModal } from "../../components/official-documents/DocumentTextExtractionModal";

import {
  officialDocumentService,
  type OfficialDocumentCreate,
  type OfficialDocumentUpdate,
} from "../../services/officialDocumentService";

import {
  catalogAdmin,
  type Institution as CatalogInstitution,
} from "../../services/catalogAdminService";

import type {
  OfficialDocument,
  OfficialDocumentCategory,
  OfficialDocumentStatus,
  OfficialDocumentTextExtraction,
  OfficialDocumentVersion,
} from "../../types";

const CATEGORY_LABELS: Record<OfficialDocumentCategory, string> = {
  programs: "Programmes",
  admission_conditions: "Conditions d'admission",
  faq: "FAQ",
  procedures: "Procédures",
  brochures: "Brochures",
  institutional: "Institutionnel",
};

const STATUS_LABELS: Record<OfficialDocumentStatus, string> = {
  draft: "Brouillon",
  published: "Publié",
  archived: "Archivé",
};

const STATUS_TONES: Record<
  OfficialDocumentStatus,
  "slate" | "green" | "amber"
> = {
  draft: "amber",
  published: "green",
  archived: "slate",
};

const CATEGORIES = Object.keys(CATEGORY_LABELS) as OfficialDocumentCategory[];

const PDF_MIME_TYPE = "application/pdf";
const DOCX_MIME_TYPE =
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
const PNG_MIME_TYPE = "image/png";
const JPEG_MIME_TYPE = "image/jpeg";

const ALLOWED_UPLOAD_MIME_TYPES = new Set([
  PDF_MIME_TYPE,
  DOCX_MIME_TYPE,
  JPEG_MIME_TYPE,
  PNG_MIME_TYPE,
]);

function isExtractableVersion(version: OfficialDocumentVersion): boolean {
  const normalizedMime = (version.mime_type || "")
    .split(";")[0]
    .trim()
    .toLowerCase();

  if (ALLOWED_UPLOAD_MIME_TYPES.has(normalizedMime)) {
    return true;
  }

  const lowerName = (version.original_filename || "").toLowerCase();
  return (
    lowerName.endsWith(".pdf") ||
    lowerName.endsWith(".docx") ||
    lowerName.endsWith(".png") ||
    lowerName.endsWith(".jpg") ||
    lowerName.endsWith(".jpeg")
  );
}

function formatExtractionError(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401) {
      return err.message || "Authentification requise. Veuillez vous reconnecter.";
    }
    if (err.status === 403) {
      return (
        err.message ||
        "Vous n'êtes pas autorisé à extraire le texte de ce document."
      );
    }
    if (err.status === 404) {
      return (
        err.message ||
        "Document, version ou fichier physique introuvable."
      );
    }
    if (err.status === 415) {
      return (
        err.message ||
        "L'extraction est disponible uniquement pour les fichiers PDF, DOCX, PNG et JPEG."
      );
    }
    if (err.status === 503) {
      return (
        err.message ||
        "Le moteur OCR est temporairement indisponible sur le serveur."
      );
    }
    if (err.status === 504) {
      return (
        err.message ||
        "Le traitement OCR a expiré (délai maximal dépassé)."
      );
    }
    if (err.status === 422) {
      return (
        err.message ||
        "Impossible d'extraire le texte de ce document."
      );
    }
    return err.message;
  }

  return errorMessage(err, "Impossible d'extraire le texte du document.");
}

const EMPTY_FORM = {
  title: "",
  description: "",
  category: "programs" as OfficialDocumentCategory,
  institution_id: "",
  program_id: "",
};

function formatDate(value: string | null | undefined): string {
  if (!value) return "—";

  return new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} octets`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} Ko`;

  return `${(bytes / (1024 * 1024)).toFixed(1)} Mo`;
}

function institutionCodeFromRole(role: string): string | null {
  if (role === "academic_iit") return "IIT";
  if (role === "academic_isb") return "ISB";
  return null;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();

  URL.revokeObjectURL(url);
}

interface DocumentFormProps {
  initialValue: typeof EMPTY_FORM;
  institutions: CatalogInstitution[];
  fixedInstitutionId: number | null;
  editing: boolean;
  saving: boolean;
  onClose: () => void;
  onSubmit: (data: OfficialDocumentCreate | OfficialDocumentUpdate) => void;
}

const DocumentForm: React.FC<DocumentFormProps> = ({
  initialValue,
  institutions,
  fixedInstitutionId,
  editing,
  saving,
  onClose,
  onSubmit,
}) => {
  const [form, setForm] = useState(initialValue);

  useEffect(() => {
    setForm(initialValue);
  }, [initialValue]);

  const change = (field: keyof typeof EMPTY_FORM, value: string) => {
    setForm((previous) => ({ ...previous, [field]: value }));
  };

  const submit = (event: React.FormEvent) => {
    event.preventDefault();

    if (!form.title.trim()) return;

    if (editing) {
      const data: OfficialDocumentUpdate = {
        title: form.title.trim(),
        description: form.description.trim() || null,
        category: form.category,
        program_id: form.program_id ? Number(form.program_id) : null,
      };

      onSubmit(data);
      return;
    }

    if (!form.institution_id) return;

    const data: OfficialDocumentCreate = {
      title: form.title.trim(),
      description: form.description.trim() || null,
      category: form.category,
      institution_id: Number(form.institution_id),
      program_id: form.program_id ? Number(form.program_id) : null,
    };

    onSubmit(data);
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <Field label="Titre du document" required>
        <input
          className={inputClass}
          value={form.title}
          onChange={(event) => change("title", event.target.value)}
          placeholder="Ex. Guide d'admission 2027"
          maxLength={255}
          required
        />
      </Field>

      <Field label="Description">
        <textarea
          className={inputClass}
          value={form.description}
          onChange={(event) => change("description", event.target.value)}
          placeholder="Description du document..."
          rows={3}
        />
      </Field>

      <Field label="Catégorie" required>
        <select
          className={inputClass}
          value={form.category}
          onChange={(event) => change("category", event.target.value)}
        >
          {CATEGORIES.map((category) => (
            <option key={category} value={category}>
              {CATEGORY_LABELS[category]}
            </option>
          ))}
        </select>
      </Field>

      {!editing && (
        <Field label="Établissement" required>
          <select
            className={inputClass}
            value={
              fixedInstitutionId !== null
                ? String(fixedInstitutionId)
                : form.institution_id
            }
            onChange={(event) => change("institution_id", event.target.value)}
            disabled={fixedInstitutionId !== null}
            required
          >
            <option value="">Sélectionner un établissement</option>
            {institutions.map((institution) => (
              <option key={institution.id} value={institution.id}>
                {institution.institution_name}
              </option>
            ))}
          </select>
        </Field>
      )}

      <Field
        label="Identifiant de formation (facultatif)"
        hint="Laissez vide pour un document applicable à tout l'établissement."
      >
        <input
          className={inputClass}
          type="number"
          min="1"
          value={form.program_id}
          onChange={(event) => change("program_id", event.target.value)}
          placeholder="Ex. 12"
        />
      </Field>

      <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
        <Button variant="secondary" onClick={onClose} disabled={saving}>
          Annuler
        </Button>

        <Button type="submit" loading={saving}>
          {editing ? "Enregistrer" : "Créer le document"}
        </Button>
      </div>
    </form>
  );
};

export const OfficialDocumentsPage: React.FC = () => {
  const { role } = useAuth();
  const toast = useToast();

  const [documents, setDocuments] = useState<OfficialDocument[]>([]);
  const [institutions, setInstitutions] = useState<CatalogInstitution[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [institutionFilter, setInstitutionFilter] = useState("all");

  const [formOpen, setFormOpen] = useState(false);
  const [editingDocument, setEditingDocument] =
    useState<OfficialDocument | null>(null);
  const [formInitialValue, setFormInitialValue] = useState(EMPTY_FORM);

  const [uploadDocument, setUploadDocument] = useState<OfficialDocument | null>(
    null,
  );
  const [selectedFile, setSelectedFile] = useState<File | null>(null);

  const [detailsDocument, setDetailsDocument] =
    useState<OfficialDocument | null>(null);

  const [extractionTarget, setExtractionTarget] = useState<{
    document: OfficialDocument;
    version: OfficialDocumentVersion;
  } | null>(null);
  const [extractingVersionId, setExtractingVersionId] = useState<string | null>(
    null,
  );
  const [extractionResult, setExtractionResult] =
    useState<OfficialDocumentTextExtraction | null>(null);
  const [extractionError, setExtractionError] = useState<string | null>(null);
  const extractionRequestIdRef = useRef(0);

  const [confirmation, setConfirmation] = useState<{
    type: "publish" | "archive" | "delete";
    document: OfficialDocument;
  } | null>(null);

  const institutionCode = institutionCodeFromRole(role);
  const isAdmin = role === "admin";
  const canExtractText =
    role === "admin" || role === "academic_iit" || role === "academic_isb";

  const fixedInstitutionId = useMemo(() => {
    if (!institutionCode) return null;

    const institution = institutions.find(
      (item) => item.institution_code === institutionCode,
    );

    return institution?.id ?? null;
  }, [institutions, institutionCode]);

  const institutionName = useCallback(
    (id: number) =>
      institutions.find((item) => item.id === id)?.institution_name ??
      `Établissement #${id}`,
    [institutions],
  );

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const [institutionRows, documentRows] = await Promise.all([
        catalogAdmin.institutions(),
        officialDocumentService.listManaged(),
      ]);

      setInstitutions(institutionRows);
      setDocuments(documentRows);
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "Impossible de charger les documents officiels.";

      setError(message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const filteredDocuments = useMemo(() => {
    return documents.filter((document) => {
      const matchesSearch =
        document.title.toLowerCase().includes(search.toLowerCase()) ||
        (document.description || "")
          .toLowerCase()
          .includes(search.toLowerCase());

      const matchesStatus =
        statusFilter === "all" || document.status === statusFilter;

      const matchesCategory =
        categoryFilter === "all" || document.category === categoryFilter;

      const matchesInstitution =
        institutionFilter === "all" ||
        String(document.institution_id) === institutionFilter;

      return (
        matchesSearch && matchesStatus && matchesCategory && matchesInstitution
      );
    });
  }, [documents, search, statusFilter, categoryFilter, institutionFilter]);

  const statistics = useMemo(
    () => ({
      total: documents.length,
      published: documents.filter((d) => d.status === "published").length,
      drafts: documents.filter((d) => d.status === "draft").length,
      archived: documents.filter((d) => d.status === "archived").length,
    }),
    [documents],
  );

  const openCreateForm = () => {
    setEditingDocument(null);

    setFormInitialValue({
      ...EMPTY_FORM,
      institution_id:
        fixedInstitutionId !== null ? String(fixedInstitutionId) : "",
    });

    setFormOpen(true);
  };

  const openEditForm = (document: OfficialDocument) => {
    setEditingDocument(document);

    setFormInitialValue({
      title: document.title,
      description: document.description || "",
      category: document.category,
      institution_id: String(document.institution_id),
      program_id: document.program_id ? String(document.program_id) : "",
    });

    setFormOpen(true);
  };

  const saveDocument = async (
    data: OfficialDocumentCreate | OfficialDocumentUpdate,
  ) => {
    setSaving(true);

    try {
      if (editingDocument) {
        await officialDocumentService.update(
          editingDocument.id,
          data as OfficialDocumentUpdate,
        );

        toast.success(
          "Document modifié",
          "Les informations ont été mises à jour.",
        );
      } else {
        await officialDocumentService.create(data as OfficialDocumentCreate);

        toast.success(
          "Document créé",
          "Le brouillon a été créé. Ajoutez maintenant un fichier.",
        );
      }

      setFormOpen(false);
      setEditingDocument(null);
      await loadData();
    } catch (err) {
      toast.error(
        "Erreur",
        err instanceof Error ? err.message : "Opération impossible.",
      );
    } finally {
      setSaving(false);
    }
  };

  const uploadVersion = async () => {
    if (!uploadDocument || !selectedFile) {
      toast.warning("Fichier manquant", "Sélectionnez un fichier.");
      return;
    }

    const isDocxByName = selectedFile.name.toLowerCase().endsWith(".docx");
    const hasMissingOrGenericMime =
      !selectedFile.type || selectedFile.type === "application/octet-stream";
    const effectiveMimeType =
      hasMissingOrGenericMime && isDocxByName
        ? DOCX_MIME_TYPE
        : selectedFile.type;

    if (!ALLOWED_UPLOAD_MIME_TYPES.has(effectiveMimeType)) {
      toast.error(
        "Format non autorisé",
        "Sélectionnez un fichier PDF, DOCX, JPEG ou PNG.",
      );
      return;
    }

    if (selectedFile.size > 10 * 1024 * 1024) {
      toast.error(
        "Fichier trop volumineux",
        "La taille maximale autorisée est de 10 Mo.",
      );
      return;
    }

    const fileToUpload =
      hasMissingOrGenericMime && isDocxByName
        ? new File([selectedFile], selectedFile.name, { type: DOCX_MIME_TYPE })
        : selectedFile;

    setSaving(true);

    try {
      await officialDocumentService.uploadVersion(
        uploadDocument.id,
        fileToUpload,
      );

      toast.success("Version ajoutée", "Le fichier a été envoyé avec succès.");

      setUploadDocument(null);
      setSelectedFile(null);
      await loadData();
    } catch (err) {
      toast.error(
        "Échec de l'envoi",
        err instanceof Error ? err.message : "Upload impossible.",
      );
    } finally {
      setSaving(false);
    }
  };

  const executeAction = async () => {
    if (!confirmation) return;

    const { type, document } = confirmation;
    setSaving(true);

    try {
      if (type === "publish") {
        await officialDocumentService.publish(document.id);
        toast.success("Document publié", "Le document est maintenant public.");
      }

      if (type === "archive") {
        await officialDocumentService.archive(document.id);
        toast.success("Document archivé", "Le document a été archivé.");
      }

      if (type === "delete") {
        await officialDocumentService.delete(document.id);
        toast.success("Document supprimé", "Le document a été supprimé.");
      }

      setConfirmation(null);
      await loadData();
    } catch (err) {
      toast.error(
        "Opération impossible",
        err instanceof Error ? err.message : "Une erreur est survenue.",
      );
    } finally {
      setSaving(false);
    }
  };

  const downloadVersion = async (
    document: OfficialDocument,
    version: OfficialDocumentVersion,
  ) => {
    try {
      const result = await officialDocumentService.downloadManagedVersion(
        document.id,
        version.id,
      );

      downloadBlob(result.blob, result.filename || version.original_filename);

      toast.success("Téléchargement démarré");
    } catch (err) {
      toast.error(
        "Téléchargement impossible",
        err instanceof Error ? err.message : "Une erreur est survenue.",
      );
    }
  };

  const closeExtractionModal = () => {
    extractionRequestIdRef.current += 1;
    setExtractingVersionId(null);
    setExtractionTarget(null);
    setExtractionResult(null);
    setExtractionError(null);
  };

  const extractVersionText = async (
    document: OfficialDocument,
    version: OfficialDocumentVersion,
  ) => {
    if (!canExtractText || extractingVersionId !== null) {
      return;
    }

    const requestId = ++extractionRequestIdRef.current;

    setExtractionTarget({ document, version });
    setExtractionResult(null);
    setExtractionError(null);
    setExtractingVersionId(version.id);

    try {
      const result = await officialDocumentService.extractVersionText(
        document.id,
        version.id,
      );

      if (extractionRequestIdRef.current !== requestId) {
        return;
      }

      setExtractionResult(result);

      if (result.status === "empty") {
        toast.warning(
          "Aucun texte détecté",
          result.warnings[0] ||
            "Le document ne contient pas de texte extractible.",
        );
      } else {
        toast.success(
          "Texte extrait",
          `Extraction terminée pour ${result.filename}.`,
        );
      }
    } catch (err) {
      if (extractionRequestIdRef.current !== requestId) {
        return;
      }

      const message = formatExtractionError(err);
      setExtractionError(message);
      toast.error("Extraction impossible", message);
    } finally {
      if (extractionRequestIdRef.current === requestId) {
        setExtractingVersionId(null);
      }
    }
  };

  if (loading) {
    return <LoadingState label="Chargement des documents officiels..." />;
  }

  if (error) {
    return (
      <div className="mx-auto max-w-7xl px-4 py-8 sm:px-6">
        <ErrorState message={error} onRetry={() => void loadData()} />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6">
      <PageHeader
        eyebrow="Espace académique · SA-42"
        title="Documents officiels"
        description="Centralisez les documents institutionnels, gérez leurs versions et contrôlez leur publication."
        actions={
          <>
            <Button
              variant="secondary"
              icon={RefreshCw}
              onClick={() => void loadData()}
            >
              Actualiser
            </Button>

            <Button icon={Plus} onClick={openCreateForm}>
              Nouveau document
            </Button>
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[
          {
            label: "Total",
            value: statistics.total,
            icon: FileText,
            tone: "text-slate-700 bg-slate-100",
          },
          {
            label: "Publiés",
            value: statistics.published,
            icon: Eye,
            tone: "text-emerald-700 bg-emerald-50",
          },
          {
            label: "Brouillons",
            value: statistics.drafts,
            icon: Edit3,
            tone: "text-amber-700 bg-amber-50",
          },
          {
            label: "Archivés",
            value: statistics.archived,
            icon: Archive,
            tone: "text-slate-600 bg-slate-100",
          },
        ].map((item) => {
          const Icon = item.icon;

          return (
            <Card key={item.label} className="p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-500">
                  {item.label}
                </span>
                <span className={`rounded-xl p-2 ${item.tone}`}>
                  <Icon className="h-4 w-4" />
                </span>
              </div>
              <p className="mt-3 text-2xl font-extrabold text-navy-900">
                {item.value}
              </p>
            </Card>
          );
        })}
      </div>

      <Card className="space-y-4 p-4">
        <div className="flex items-center gap-2 text-sm font-bold text-navy-900">
          <Filter className="h-4 w-4" />
          Filtres
        </div>

        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-4">
          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              className={`${inputClass} pl-9`}
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Rechercher un document..."
            />
          </div>

          <select
            className={inputClass}
            value={statusFilter}
            onChange={(event) => setStatusFilter(event.target.value)}
          >
            <option value="all">Tous les statuts</option>
            <option value="draft">Brouillons</option>
            <option value="published">Publiés</option>
            <option value="archived">Archivés</option>
          </select>

          <select
            className={inputClass}
            value={categoryFilter}
            onChange={(event) => setCategoryFilter(event.target.value)}
          >
            <option value="all">Toutes les catégories</option>
            {CATEGORIES.map((category) => (
              <option key={category} value={category}>
                {CATEGORY_LABELS[category]}
              </option>
            ))}
          </select>

          {isAdmin && (
            <select
              className={inputClass}
              value={institutionFilter}
              onChange={(event) => setInstitutionFilter(event.target.value)}
            >
              <option value="all">Tous les établissements</option>
              {institutions.map((institution) => (
                <option key={institution.id} value={institution.id}>
                  {institution.institution_name}
                </option>
              ))}
            </select>
          )}
        </div>
      </Card>

      <div className="flex items-center justify-between">
        <h2 className="text-sm font-bold text-navy-900">
          Documents ({filteredDocuments.length})
        </h2>
        <span className="text-xs text-slate-500">
          {institutionCode
            ? `Établissement : ${institutionCode}`
            : "Vue administrateur"}
        </span>
      </div>

      {filteredDocuments.length === 0 ? (
        <Card className="p-5">
          <EmptyState
            icon={BookOpen}
            title="Aucun document trouvé"
            description="Aucun document ne correspond à vos critères. Vous pouvez créer un nouveau document."
            action={
              <Button size="sm" icon={Plus} onClick={openCreateForm}>
                Créer un document
              </Button>
            }
          />
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {filteredDocuments.map((document) => (
            <Card key={document.id} className="space-y-4 p-5">
              <div className="flex items-start justify-between gap-3">
                <div className="flex min-w-0 gap-3">
                  <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-sky-50 text-sky-700">
                    <FileText className="h-5 w-5" />
                  </div>

                  <div className="min-w-0">
                    <h3 className="truncate font-bold text-navy-900">
                      {document.title}
                    </h3>
                    <p className="mt-1 text-xs text-slate-500">
                      {institutionName(document.institution_id)}
                    </p>
                  </div>
                </div>

                <Badge tone={STATUS_TONES[document.status]}>
                  {STATUS_LABELS[document.status]}
                </Badge>
              </div>

              {document.description && (
                <p className="line-clamp-2 text-sm text-slate-600">
                  {document.description}
                </p>
              )}

              <div className="flex flex-wrap gap-2">
                <Badge tone="sky">{CATEGORY_LABELS[document.category]}</Badge>
                <Badge tone="slate">
                  {document.versions.length} version(s)
                </Badge>
                {document.program_id !== null && (
                  <Badge tone="teal">Formation #{document.program_id}</Badge>
                )}
              </div>

              <div className="text-xs text-slate-500">
                Créé le {formatDate(document.created_at)}
                {document.published_at &&
                  ` · Publié le ${formatDate(document.published_at)}`}
              </div>

              <div className="flex flex-wrap gap-2 border-t border-slate-100 pt-3">
                <Button
                  size="sm"
                  variant="secondary"
                  icon={Eye}
                  onClick={() => setDetailsDocument(document)}
                >
                  Détails
                </Button>

                <Button
                  size="sm"
                  variant="secondary"
                  icon={Edit3}
                  onClick={() => openEditForm(document)}
                  disabled={document.status === "archived"}
                >
                  Modifier
                </Button>

                <Button
                  size="sm"
                  variant="secondary"
                  icon={Upload}
                  onClick={() => {
                    setUploadDocument(document);
                    setSelectedFile(null);
                  }}
                  disabled={document.status === "archived"}
                >
                  Ajouter une version
                </Button>

                {document.status === "draft" && (
                  <Button
                    size="sm"
                    variant="success"
                    icon={Send}
                    onClick={() =>
                      setConfirmation({ type: "publish", document })
                    }
                    disabled={document.versions.length === 0}
                  >
                    Publier
                  </Button>
                )}

                {document.status === "published" && (
                  <Button
                    size="sm"
                    variant="secondary"
                    icon={Archive}
                    onClick={() =>
                      setConfirmation({ type: "archive", document })
                    }
                  >
                    Archiver
                  </Button>
                )}

                {isAdmin && document.status !== "published" && (
                  <Button
                    size="sm"
                    variant="danger"
                    icon={Trash2}
                    onClick={() =>
                      setConfirmation({ type: "delete", document })
                    }
                  >
                    Supprimer
                  </Button>
                )}
              </div>
            </Card>
          ))}
        </div>
      )}

      <Modal
        open={formOpen}
        title={
          editingDocument ? "Modifier le document" : "Nouveau document officiel"
        }
        description="Renseignez les informations du document."
        onClose={() => {
          if (!saving) setFormOpen(false);
        }}
        size="lg"
      >
        <DocumentForm
          initialValue={formInitialValue}
          institutions={institutions}
          fixedInstitutionId={fixedInstitutionId}
          editing={!!editingDocument}
          saving={saving}
          onClose={() => setFormOpen(false)}
          onSubmit={saveDocument}
        />
      </Modal>

      <Modal
        open={!!uploadDocument}
        title="Ajouter une version"
        description={
          uploadDocument ? `Document : ${uploadDocument.title}` : undefined
        }
        onClose={() => {
          if (!saving) {
            setUploadDocument(null);
            setSelectedFile(null);
          }
        }}
      >
        <div className="space-y-4">
          <Field
            label="Fichier"
            required
            hint="Formats acceptés : PDF, DOCX, JPEG, PNG. Taille maximale : 10 Mo."
          >
            <input
              type="file"
              accept=".pdf,.docx,.jpg,.jpeg,.png,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,image/jpeg,image/png"
              className={inputClass}
              onChange={(event) =>
                setSelectedFile(event.target.files?.[0] ?? null)
              }
            />
          </Field>

          {selectedFile && (
            <div className="rounded-xl bg-slate-50 p-3 text-sm">
              <p className="font-semibold text-navy-900">{selectedFile.name}</p>
              <p className="mt-1 text-xs text-slate-500">
                {formatFileSize(selectedFile.size)}
              </p>
            </div>
          )}

          <div className="flex justify-end gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                setUploadDocument(null);
                setSelectedFile(null);
              }}
              disabled={saving}
            >
              Annuler
            </Button>

            <Button
              icon={Upload}
              loading={saving}
              disabled={!selectedFile}
              onClick={() => void uploadVersion()}
            >
              Envoyer le fichier
            </Button>
          </div>
        </div>
      </Modal>

      <Modal
        open={!!detailsDocument}
        title="Détails du document"
        description={detailsDocument?.title}
        onClose={() => {
          if (!extractionTarget) setDetailsDocument(null);
        }}
        size="lg"
      >
        {detailsDocument && (
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <p className="text-xs text-slate-500">Établissement</p>
                <p className="text-sm font-semibold">
                  {institutionName(detailsDocument.institution_id)}
                </p>
              </div>

              <div>
                <p className="text-xs text-slate-500">Catégorie</p>
                <p className="text-sm font-semibold">
                  {CATEGORY_LABELS[detailsDocument.category]}
                </p>
              </div>

              <div>
                <p className="text-xs text-slate-500">Statut</p>
                <Badge tone={STATUS_TONES[detailsDocument.status]}>
                  {STATUS_LABELS[detailsDocument.status]}
                </Badge>
              </div>

              <div>
                <p className="text-xs text-slate-500">Date de création</p>
                <p className="text-sm font-semibold">
                  {formatDate(detailsDocument.created_at)}
                </p>
              </div>
            </div>

            {detailsDocument.description && (
              <div>
                <p className="text-xs font-semibold text-slate-500">
                  Description
                </p>
                <p className="mt-1 text-sm text-slate-700">
                  {detailsDocument.description}
                </p>
              </div>
            )}

            <div className="border-t border-slate-100 pt-4">
              <h3 className="mb-3 text-sm font-bold text-navy-900">
                Historique des versions
              </h3>

              {detailsDocument.versions.length === 0 ? (
                <p className="text-sm text-slate-500">
                  Aucune version disponible.
                </p>
              ) : (
                <div className="space-y-2">
                  {detailsDocument.versions
                    .slice()
                    .sort((a, b) => b.version_number - a.version_number)
                    .map((version) => (
                      <div
                        key={version.id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3"
                      >
                        <div className="min-w-0">
                          <p className="truncate text-sm font-semibold text-navy-900">
                            Version {version.version_number} ·{" "}
                            {version.original_filename}
                          </p>
                          <p className="mt-1 text-xs text-slate-500">
                            {formatFileSize(version.file_size_bytes)} ·{" "}
                            {formatDate(version.uploaded_at)}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-2">
                          {canExtractText && isExtractableVersion(version) && (
                            <Button
                              size="sm"
                              variant="secondary"
                              icon={FileSearch}
                              loading={extractingVersionId === version.id}
                              disabled={extractingVersionId !== null}
                              onClick={() =>
                                void extractVersionText(
                                  detailsDocument,
                                  version,
                                )
                              }
                            >
                              Extraire le texte
                            </Button>
                          )}

                          <Button
                            size="sm"
                            variant="secondary"
                            icon={Download}
                            onClick={() =>
                              void downloadVersion(detailsDocument, version)
                            }
                          >
                            Télécharger
                          </Button>
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>

      <DocumentTextExtractionModal
        open={!!extractionTarget}
        documentTitle={extractionTarget?.document.title}
        version={extractionTarget?.version ?? null}
        loading={
          !!extractionTarget &&
          extractingVersionId === extractionTarget.version.id
        }
        error={extractionError}
        result={extractionResult}
        onClose={closeExtractionModal}
        onRetry={
          extractionTarget
            ? () =>
                void extractVersionText(
                  extractionTarget.document,
                  extractionTarget.version,
                )
            : undefined
        }
      />

      <ConfirmDialog
        open={!!confirmation}
        title={
          confirmation?.type === "publish"
            ? "Publier le document ?"
            : confirmation?.type === "archive"
              ? "Archiver le document ?"
              : "Supprimer définitivement le document ?"
        }
        message={
          confirmation?.type === "publish"
            ? "Le document et ses versions seront accessibles depuis l'espace public."
            : confirmation?.type === "archive"
              ? "Le document ne sera plus proposé dans la liste publique."
              : "Cette action est définitive. Le document et ses versions seront supprimés."
        }
        confirmLabel={
          confirmation?.type === "publish"
            ? "Publier"
            : confirmation?.type === "archive"
              ? "Archiver"
              : "Supprimer"
        }
        tone={confirmation?.type === "delete" ? "danger" : "primary"}
        loading={saving}
        onCancel={() => setConfirmation(null)}
        onConfirm={() => void executeAction()}
      />
    </div>
  );
};

export default OfficialDocumentsPage;
