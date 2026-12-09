// SA-21 — Informations officielles d'une formation (lecture publique).
// Seuls les tarifs publiés ET en cours de validité sont renvoyés par l'API.
import React, { useEffect, useState } from 'react';
import { CalendarRange, ClipboardCheck, Layers, Wallet } from 'lucide-react';
import { ApiProgramDetail, catalogService, formatAmount } from '../../services/catalogService';
import { errorMessage } from '../../services/api';
import { LoadingState } from '../ui';

const fmtDate = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString('fr-FR');

export const OfficialProgramInfo: React.FC<{ apiId?: number }> = ({ apiId }) => {
  const [detail, setDetail] = useState<ApiProgramDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!apiId) return;
    let cancelled = false;
    setDetail(null);
    setError(null);
    catalogService.getProgramDetail(apiId)
      .then(d => !cancelled && setDetail(d))
      .catch(e => !cancelled && setError(errorMessage(e)));
    return () => { cancelled = true; };
  }, [apiId]);

  if (!apiId) {
    return (
      <p className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
        Mode hors ligne : les tarifs et conditions officiels ne peuvent pas être affichés.
      </p>
    );
  }
  if (error) return <p className="rounded-xl bg-red-50 p-3 text-xs text-red-700">{error}</p>;
  if (!detail) return <LoadingState label="Chargement des informations officielles…" className="py-4" />;

  return (
    <div className="space-y-5">
      <section>
        <h4 className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase text-navy-900">
          <ClipboardCheck className="h-3.5 w-3.5 text-sky-600" /> Conditions d'admission officielles
        </h4>
        {detail.admission_requirements.length ? (
          <div className="space-y-2">
            {detail.admission_requirements.map(r => (
              <dl key={r.id} className="grid gap-1.5 rounded-lg border border-slate-100 bg-slate-50 p-3 sm:grid-cols-2">
                {([
                  ['Diplôme requis', r.required_diploma], ['Procédure', r.admission_process],
                  ['Pièces à fournir', r.required_documents], ['Autres conditions', r.additional_conditions],
                ] as const).filter(([, v]) => v).map(([label, value]) => (
                  <div key={label}>
                    <dt className="text-[10px] font-semibold uppercase text-slate-400">{label}</dt>
                    <dd className="whitespace-pre-line text-slate-700">{value}</dd>
                  </div>
                ))}
              </dl>
            ))}
          </div>
        ) : <p className="text-slate-500">Conditions non encore publiées dans le catalogue.</p>}
      </section>

      {detail.specializations.length > 0 && (
        <section>
          <h4 className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase text-navy-900">
            <Layers className="h-3.5 w-3.5 text-sky-600" /> Spécialités
          </h4>
          <div className="flex flex-wrap gap-1.5">
            {detail.specializations.map(s => (
              <span key={s.id} title={s.description || undefined} className="rounded-md bg-sky-50 px-2.5 py-1 text-[11px] font-medium text-sky-800">{s.name}</span>
            ))}
          </div>
        </section>
      )}

      <section>
        <h4 className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase text-navy-900">
          <Wallet className="h-3.5 w-3.5 text-sky-600" /> Tarifs et modalités de paiement
        </h4>
        {detail.fees.length ? (
          <div className="space-y-2">
            {detail.fees.map(fee => (
              <div key={fee.id} className="rounded-lg border border-slate-200 p-3">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="font-semibold text-slate-800">{fee.category}</span>
                  <span className="text-sm font-extrabold text-navy-900">
                    {formatAmount(fee.amount, fee.currency)}{fee.period ? ` / ${fee.period}` : ''}
                  </span>
                </div>
                {(fee.academic_year || fee.valid_until || fee.valid_from) && (
                  <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                    <CalendarRange className="h-3 w-3" />
                    {fee.academic_year && <>Année {fee.academic_year}</>}
                    {fee.valid_until && <> · valable jusqu'au {fmtDate(fee.valid_until)}</>}
                    {!fee.valid_until && fee.valid_from && <> · en vigueur depuis le {fmtDate(fee.valid_from)}</>}
                  </p>
                )}
                {fee.payment_terms && <p className="mt-1 text-slate-600">{fee.payment_terms}</p>}
                {!!fee.payment_schedule?.length && (
                  <ul className="mt-1 space-y-0.5 text-slate-600">
                    {fee.payment_schedule.map((i, idx) => (
                      <li key={idx}>• {i.label} : {i.percentage ? `${Number(i.percentage)} %` : formatAmount(i.amount, fee.currency)}
                        {i.due_date && ` — avant le ${fmtDate(i.due_date)}`}</li>
                    ))}
                  </ul>
                )}
                {!fee.payment_schedule?.length && fee.installments_count && (
                  <p className="mt-1 text-slate-600">Paiement possible en {fee.installments_count} versement(s).</p>
                )}
              </div>
            ))}
          </div>
        ) : <p className="text-slate-500">Aucun tarif officiel publié pour le moment.</p>}
      </section>
    </div>
  );
};
