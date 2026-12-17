import React, { useState } from "react";
import { AlertTriangle, Check, Copy, FileText } from "lucide-react";

import {
  Badge,
  Button,
  ErrorState,
  LoadingState,
  Modal,
} from "../ui";

import type {
  OfficialDocumentTextExtraction,
  OfficialDocumentVersion,
} from "../../types";

interface DocumentTextExtractionModalProps {
  open: boolean;
  documentTitle?: string;
  version: OfficialDocumentVersion | null;
  loading: boolean;
  error: string | null;
  result: OfficialDocumentTextExtraction | null;
  onClose: () => void;
  onRetry?: () => void;
}

export const DocumentTextExtractionModal: React.FC<
  DocumentTextExtractionModalProps
> = ({
  open,
  documentTitle,
  version,
  loading,
  error,
  result,
  onClose,
  onRetry,
}) => {
  const [copiedVersionId, setCopiedVersionId] = useState<string | null>(null);
  const currentVersionKey = result?.version_id ?? version?.id ?? null;
  const copied = open && currentVersionKey !== null && copiedVersionId === currentVersionKey;

  const handleCopy = async () => {
    if (!result?.text || !currentVersionKey) return;

    try {
      await navigator.clipboard.writeText(result.text);
      setCopiedVersionId(currentVersionKey);
      window.setTimeout(() => {
        setCopiedVersionId((prev) =>
          prev === currentVersionKey ? null : prev,
        );
      }, 2000);
    } catch {
      setCopiedVersionId(null);
    }
  };

  const versionLabel = version ? `Version ${version.version_number}` : "";
  const filename = result?.filename || version?.original_filename || "";
  const descriptionParts = [documentTitle, versionLabel, filename].filter(
    Boolean,
  );

  const hasText = Boolean(result && result.text.trim().length > 0);
  const warnings = result?.warnings ?? [];

  return (
    <Modal
      open={open}
      title="Texte extrait du document"
      description={descriptionParts.join(" · ") || undefined}
      onClose={onClose}
      size="lg"
      footer={
        <>
          {hasText && !loading && !error && (
            <Button
              variant="secondary"
              size="sm"
              icon={copied ? Check : Copy}
              onClick={() => void handleCopy()}
            >
              {copied ? "Texte copié" : "Copier le texte"}
            </Button>
          )}
          <Button variant="primary" size="sm" onClick={onClose}>
            Fermer
          </Button>
        </>
      }
    >
      {loading ? (
        <LoadingState label="Extraction et reconnaissance OCR en cours..." />
      ) : error ? (
        <ErrorState message={error} onRetry={onRetry} />
      ) : result ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={result.status === "success" ? "green" : "amber"}>
              {result.status === "success"
                ? "Extraction réussie"
                : result.status === "partial"
                  ? "Extraction partielle"
                  : "Aucun texte extractible"}
            </Badge>

            {result.extraction_method && (
              <Badge tone={result.ocr_used ? "teal" : "slate"}>
                {result.extraction_method === "hybrid"
                  ? "Hybride (natif + OCR)"
                  : result.extraction_method === "ocr"
                    ? "OCR"
                    : "Extraction native"}
              </Badge>
            )}

            {result.page_count !== null && (
              <Badge tone="sky">
                {result.page_count} page{result.page_count > 1 ? "s" : ""}
              </Badge>
            )}

            {(() => {
              const ocrPagesWithText =
                result.pages && result.pages.length > 0
                  ? result.pages
                      .filter((p) => p.source === "ocr")
                      .map((p) => p.page)
                  : (result.ocr_pages ?? []);
              if (ocrPagesWithText.length === 0) return null;
              return (
                <Badge tone="teal">
                  OCR page{ocrPagesWithText.length > 1 ? "s" : ""} :{" "}
                  {ocrPagesWithText.join(", ")}
                </Badge>
              );
            })()}

            {result.ocr_confidence !== null &&
              result.ocr_confidence !== undefined && (
                <Badge tone="slate">
                  Confiance OCR : ~{Math.round(result.ocr_confidence)} %
                </Badge>
              )}

            <Badge tone="slate">{result.filename}</Badge>
          </div>

          {result.pages && result.pages.length > 1 && result.ocr_used && (
            <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
              <span className="font-semibold text-slate-700">
                Provenance par page :
              </span>
              {result.pages.map((p) => (
                <Badge
                  key={p.page}
                  tone={
                    p.source === "ocr"
                      ? "teal"
                      : p.source === "native"
                        ? "sky"
                        : "slate"
                  }
                >
                  P.{p.page}{" "}
                  {p.source === "ocr"
                    ? `OCR${p.ocr_confidence !== null ? ` (~${Math.round(p.ocr_confidence)}%)` : ""}`
                    : p.source === "native"
                      ? "Natif"
                      : "Vide"}
                </Badge>
              ))}
            </div>
          )}

          {warnings.length > 0 && (
            <div
              role="status"
              className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div className="space-y-1">
                  <p className="font-semibold">Avertissements</p>
                  <ul className="list-disc space-y-0.5 pl-4">
                    {warnings.map((warning, index) => (
                      <li key={`${index}-${warning}`}>{warning}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          )}

          {hasText ? (
            <div className="space-y-1.5">
              <p className="text-xs font-semibold text-slate-500">
                Contenu extrait ({result.text.length.toLocaleString("fr-FR")}{" "}
                caractères)
              </p>
              <pre className="max-h-[52vh] select-text overflow-y-auto whitespace-pre-wrap break-words rounded-xl border border-slate-200 bg-slate-50 p-4 font-sans text-sm leading-relaxed text-slate-800">
                {result.text}
              </pre>
            </div>
          ) : (
            <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-200 bg-slate-50 p-6 text-center">
              <FileText className="h-6 w-6 text-slate-400" />
              <p className="text-sm font-semibold text-navy-900">
                Aucun texte n'a pu être extrait de ce fichier.
              </p>
              <p className="max-w-md text-xs text-slate-500">
                Le document est vide ou ne contient aucun texte lisible.
              </p>
            </div>
          )}
        </div>
      ) : null}
    </Modal>
  );
};
