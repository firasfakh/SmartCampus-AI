// SA-21 — Tarifs : montant, validité, modalités de paiement, statut de publication.
import React, { useMemo, useState } from 'react';
import { Archive, Eye, EyeOff, Pencil, Plus, Send, Trash2, Undo2, Wallet, X } from 'lucide-react';
import { FEE_STATUS_LABELS, Fee, FeeStatus, catalogAdmin } from '../../services/catalogAdminService';
import { errorMessage } from '../../services/api';
import { formatAmount } from '../../services/catalogService';
import { useToast } from '../../context/ToastContext';
import {
  Badge, BadgeTone, Button, Card, ConfirmDialog, EmptyState, ErrorState, Field, FormError, IconButton, Modal, SkeletonRows, inputClass,
} from '../../components/ui';
import { cn } from '../../lib/cn';
import { SectionTitle } from './shared';
import {
  formatDate, useAsyncData,
} from './catalogForm';

const STATUS_TONES: Record<FeeStatus, BadgeTone> = { draft: 'amber', published: 'green', archived: 'slate' };

function validityLabel(fee: Fee): string {
  if (fee.valid_from && fee.valid_until) return `Du ${formatDate(fee.valid_from)} au ${formatDate(fee.valid_until)}`;
  if (fee.valid_from) return `À partir du ${formatDate(fee.valid_from)}`;
  if (fee.valid_until) return `Jusqu'au ${formatDate(fee.valid_until)}`;
  return 'Sans limite de validité';
}

function visibility(fee: Fee): { label: string; tone: BadgeTone; visible: boolean } {
  if (fee.status !== 'published') return { label: 'Non visible', tone: 'slate', visible: false };
  if (fee.is_currently_valid) return { label: 'Visible publiquement', tone: 'green', visible: true };
  const today = new Date().toISOString().slice(0, 10);
  if (fee.valid_from && fee.valid_from > today) return { label: 'Pas encore en vigueur', tone: 'sky', visible: false };
  return { label: 'Expiré', tone: 'red', visible: false };
}

// ------------------------------------------------------------------ formulaire

interface Row { label: string; due_date: string; value: string }
interface FeeForm {
  fee_category: string; fee_amount: string; fee_currency: string; fee_period: string; fee_academic_year: string;
  valid_from: string; valid_until: string; payment_terms: string; installments_count: string; fee_notes: string;
  mode: 'amount' | 'percentage'; rows: Row[]; publish: boolean;
}

const EMPTY: FeeForm = {
  fee_category: 'Frais de scolarité', fee_amount: '', fee_currency: 'TND', fee_period: 'année', fee_academic_year: '',
  valid_from: '', valid_until: '', payment_terms: '', installments_count: '', fee_notes: '', mode: 'percentage', rows: [],
  publish: false,
};

function fromFee(fee: Fee): FeeForm {
  const schedule = fee.payment_schedule || [];
  const mode = schedule.some(i => i.amount !== null) ? 'amount' : 'percentage';
  return {
    fee_category: fee.category, fee_amount: fee.amount ? String(Number(fee.amount)) : '', fee_currency: fee.currency || '',
    fee_period: fee.period || '', fee_academic_year: fee.academic_year || '', valid_from: fee.valid_from || '',
    valid_until: fee.valid_until || '', payment_terms: fee.payment_terms || '',
    installments_count: fee.installments_count ? String(fee.installments_count) : '', fee_notes: fee.notes || '',
    mode, publish: false,
    rows: schedule.map(i => ({ label: i.label, due_date: i.due_date || '', value: String(Number(mode === 'amount' ? i.amount : i.percentage)) })),
  };
}

const num = (v: string) => Number(v.replace(',', '.'));

/** Règles identiques au backend (app/schemas/catalog.py) pour un retour immédiat. */
function validateFee(f: FeeForm): string | null {
  if (!f.fee_category.trim()) return 'La catégorie est obligatoire.';
  if (f.fee_amount && (Number.isNaN(num(f.fee_amount)) || num(f.fee_amount) < 0)) return 'Montant invalide.';
  if (f.fee_amount && !/^[A-Za-z]{3}$/.test(f.fee_currency.trim())) return 'Devise attendue sur 3 lettres (ex. TND).';
  const year = f.fee_academic_year.trim().match(/^(\d{4})-(\d{4})$/);
  if (f.fee_academic_year.trim() && (!year || Number(year[2]) !== Number(year[1]) + 1)) return 'Année universitaire au format 2026-2027.';
  if (f.valid_from && f.valid_until && f.valid_until < f.valid_from) return 'La fin de validité précède le début.';
  if (f.installments_count && !(Number(f.installments_count) >= 1)) return 'Nombre de versements : au moins 1.';
  if (f.rows.length) {
    if (f.rows.some(r => !r.label.trim() || !r.value || Number.isNaN(num(r.value)) || num(r.value) <= 0)) {
      return 'Chaque échéance doit avoir un libellé et une valeur positive.';
    }
    if (f.installments_count && Number(f.installments_count) !== f.rows.length) {
      return `Le nombre de versements (${f.installments_count}) ne correspond pas à l'échéancier (${f.rows.length}).`;
    }
    const dates = f.rows.map(r => r.due_date).filter(Boolean);
    if (dates.join() !== [...dates].sort().join()) return 'Les échéances doivent être dans l\'ordre chronologique.';
    const total = f.rows.reduce((s, r) => s + num(r.value), 0);
    if (f.mode === 'percentage' && Math.abs(total - 100) > 0.001) return `La somme des pourcentages vaut ${total} % au lieu de 100 %.`;
    if (f.mode === 'amount') {
      if (!f.fee_amount) return 'Indiquez le montant total pour un échéancier en montants.';
      if (Math.abs(total - num(f.fee_amount)) > 0.0005) return `La somme des échéances (${total}) diffère du montant (${num(f.fee_amount)}).`;
    }
  }
  if (f.publish && !f.fee_amount) return 'Un tarif sans montant ne peut pas être publié.';
  return null;
}

function toBody(f: FeeForm): Record<string, unknown> {
  const opt = (v: string) => (v.trim() === '' ? null : v.trim());
  return {
    fee_category: f.fee_category.trim(),
    fee_amount: f.fee_amount ? f.fee_amount.replace(',', '.') : null,
    fee_currency: opt(f.fee_currency)?.toUpperCase() ?? null,
    fee_period: opt(f.fee_period), fee_academic_year: opt(f.fee_academic_year), fee_notes: opt(f.fee_notes),
    valid_from: opt(f.valid_from), valid_until: opt(f.valid_until), payment_terms: opt(f.payment_terms),
    installments_count: f.installments_count ? Number(f.installments_count) : (f.rows.length || null),
    payment_schedule: f.rows.length
      ? f.rows.map(r => ({
        label: r.label.trim(), due_date: r.due_date || null,
        amount: f.mode === 'amount' ? r.value.replace(',', '.') : null,
        percentage: f.mode === 'percentage' ? r.value.replace(',', '.') : null,
      }))
      : null,
  };
}

interface FeeFormProps { open: boolean; fee: Fee | null; programId: number; onClose: () => void; onSaved: () => void }

/** Monté uniquement à l'ouverture : le formulaire repart toujours de l'état du tarif. */
const FeeFormModal: React.FC<FeeFormProps> = props => (props.open ? <FeeFormDialog {...props} /> : null);

const FeeFormDialog: React.FC<FeeFormProps> = ({ fee, programId, onClose, onSaved }) => {
  const toast = useToast();
  const [form, setForm] = useState<FeeForm>(() => (fee ? fromFee(fee) : EMPTY));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const set = <K extends keyof FeeForm>(key: K, value: FeeForm[K]) => setForm(f => ({ ...f, [key]: value }));
  const setRow = (i: number, patch: Partial<Row>) => set('rows', form.rows.map((r, j) => (i === j ? { ...r, ...patch } : r)));
  const total = form.rows.reduce((s, r) => s + (Number.isNaN(num(r.value || '0')) ? 0 : num(r.value || '0')), 0);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const problem = validateFee(form);
    setError(problem);
    if (problem) return;
    setSaving(true);
    try {
      const body = toBody(form);
      if (fee) await catalogAdmin.fees.update(fee.id, body);
      else await catalogAdmin.fees.create({ ...body, program_id: programId, fee_status: form.publish ? 'published' : 'draft' });
      toast.success(fee ? 'Tarif mis à jour' : 'Tarif créé', !fee && !form.publish ? 'Enregistré en brouillon : il sera visible après publication.' : undefined);
      onSaved();
    } catch (e) {
      setError(errorMessage(e, "L'enregistrement a échoué."));
    } finally {
      setSaving(false);
    }
  };

  const input = (key: keyof FeeForm, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <input id={`fee-${key}`} value={form[key] as string} onChange={e => set(key, e.target.value as never)} className={inputClass} {...props} />
  );

  return (
    <Modal open size="lg" onClose={onClose}
      title={fee ? 'Modifier le tarif' : 'Nouveau tarif'}
      description="Seuls les tarifs publiés et dans leur période de validité sont visibles par les candidats et l'assistant IA."
      footer={(
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>Annuler</Button>
          <Button type="submit" form="fee-form" loading={saving}>{fee ? 'Enregistrer' : form.publish ? 'Créer et publier' : 'Créer en brouillon'}</Button>
        </>
      )}>
      <form id="fee-form" onSubmit={submit} noValidate className="space-y-5">
        <FormError message={error} />
        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500 sm:col-span-2">Montant</legend>
          <Field label="Catégorie" htmlFor="fee-fee_category" required className="sm:col-span-2">
            {input('fee_category', { placeholder: 'ex. Frais de scolarité, Frais d\'inscription' })}
          </Field>
          <Field label="Montant" htmlFor="fee-fee_amount" hint="Laisser vide si non encore fixé (non publiable).">
            {input('fee_amount', { inputMode: 'decimal', placeholder: 'ex. 7200' })}
          </Field>
          <Field label="Devise (ISO)" htmlFor="fee-fee_currency">{input('fee_currency', { maxLength: 3, placeholder: 'TND' })}</Field>
          <Field label="Période" htmlFor="fee-fee_period">{input('fee_period', { placeholder: 'année, semestre…' })}</Field>
          <Field label="Année universitaire" htmlFor="fee-fee_academic_year">{input('fee_academic_year', { placeholder: '2026-2027' })}</Field>
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500 sm:col-span-2">Période de validité</legend>
          <Field label="Valable à partir du" htmlFor="fee-valid_from" hint="Vide : valable immédiatement.">{input('valid_from', { type: 'date' })}</Field>
          <Field label="Valable jusqu'au" htmlFor="fee-valid_until" hint="Vide : sans date de fin.">{input('valid_until', { type: 'date', min: form.valid_from || undefined })}</Field>
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">Modalités de paiement</legend>
          <Field label="Conditions de paiement" htmlFor="fee-payment_terms">
            <textarea id="fee-payment_terms" rows={2} value={form.payment_terms} onChange={e => set('payment_terms', e.target.value)}
              className={inputClass} placeholder="ex. Paiement par virement bancaire ou chèque." />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Nombre de versements" htmlFor="fee-installments_count" hint="Doit correspondre à l'échéancier s'il est renseigné.">
              {input('installments_count', { inputMode: 'numeric', placeholder: 'ex. 3' })}
            </Field>
            <Field label="Échéancier exprimé en" htmlFor="fee-mode">
              <select id="fee-mode" value={form.mode} onChange={e => set('mode', e.target.value as FeeForm['mode'])} className={inputClass}>
                <option value="percentage">Pourcentages du total</option>
                <option value="amount">Montants</option>
              </select>
            </Field>
          </div>
          <div className="space-y-2">
            {form.rows.map((row, i) => (
              <div key={i} className="grid grid-cols-[1fr_auto] gap-2 rounded-xl border border-slate-100 bg-slate-50 p-2 sm:grid-cols-[2fr_1.3fr_1fr_auto]">
                <input aria-label={`Libellé de l'échéance ${i + 1}`} value={row.label} onChange={e => setRow(i, { label: e.target.value })}
                  className={cn(inputClass, 'bg-white')} placeholder={`Versement ${i + 1}`} />
                <IconButton icon={X} label={`Retirer l'échéance ${i + 1}`} tone="danger" className="self-center sm:order-last"
                  onClick={() => set('rows', form.rows.filter((_, j) => j !== i))} />
                <input aria-label={`Date de l'échéance ${i + 1}`} type="date" value={row.due_date} onChange={e => setRow(i, { due_date: e.target.value })}
                  className={cn(inputClass, 'bg-white')} />
                <input aria-label={`Valeur de l'échéance ${i + 1}`} inputMode="decimal" value={row.value} onChange={e => setRow(i, { value: e.target.value })}
                  className={cn(inputClass, 'bg-white')} placeholder={form.mode === 'percentage' ? '%' : form.fee_currency || 'Montant'} />
              </div>
            ))}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Button size="sm" variant="secondary" icon={Plus}
                onClick={() => set('rows', [...form.rows, { label: `Versement ${form.rows.length + 1}`, due_date: '', value: '' }])}>
                Ajouter une échéance
              </Button>
              {form.rows.length > 0 && (
                <span className={cn('text-xs font-semibold',
                  (form.mode === 'percentage' ? Math.abs(total - 100) < 0.001 : form.fee_amount && Math.abs(total - num(form.fee_amount)) < 0.0005)
                    ? 'text-emerald-700' : 'text-amber-700')}>
                  Total : {form.mode === 'percentage' ? `${total} %` : formatAmount(total, form.fee_currency)}
                  {form.mode === 'percentage' ? ' / 100 %' : form.fee_amount ? ` / ${formatAmount(form.fee_amount, form.fee_currency)}` : ''}
                </span>
              )}
            </div>
          </div>
        </fieldset>

        <Field label="Notes internes / précisions" htmlFor="fee-fee_notes">
          <textarea id="fee-fee_notes" rows={2} value={form.fee_notes} onChange={e => set('fee_notes', e.target.value)} className={inputClass} />
        </Field>

        {!fee && (
          <label className="flex items-start gap-2 rounded-xl border border-slate-200 p-3 text-sm">
            <input type="checkbox" checked={form.publish} onChange={e => set('publish', e.target.checked)} className="mt-0.5" />
            <span>
              <span className="font-semibold text-navy-900">Publier immédiatement</span>
              <span className="block text-xs text-slate-500">Sinon le tarif reste en brouillon, invisible du public, jusqu'à sa publication.</span>
            </span>
          </label>
        )}
      </form>
    </Modal>
  );
};

// ------------------------------------------------------------------ liste

const FILTERS: { value: '' | FeeStatus; label: string }[] = [
  { value: '', label: 'Tous' }, { value: 'draft', label: 'Brouillons' },
  { value: 'published', label: 'Publiés' }, { value: 'archived', label: 'Archivés' },
];

export const FeesTab: React.FC<{ programId: number }> = ({ programId }) => {
  const toast = useToast();
  const [status, setStatus] = useState<'' | FeeStatus>('');
  const fees = useAsyncData(() => catalogAdmin.fees.manage({ program_id: programId, status: status || undefined }), [programId, status], []);
  const [editing, setEditing] = useState<Fee | 'new' | null>(null);
  const [deleting, setDeleting] = useState<Fee | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const visibleCount = useMemo(() => fees.data.filter(f => visibility(f).visible).length, [fees.data]);

  const changeStatus = async (fee: Fee, next: FeeStatus) => {
    setBusyId(fee.id);
    try {
      await catalogAdmin.fees.setStatus(fee.id, next);
      toast.success(`Tarif ${FEE_STATUS_LABELS[next].toLowerCase()}`,
        next === 'published' ? 'Il est visible des candidats pendant sa période de validité.' : 'Il n\'est plus visible publiquement.');
      fees.reload();
    } catch (e) {
      toast.error('Changement de statut impossible', errorMessage(e));
    } finally {
      setBusyId(null);
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setBusyId(deleting.id);
    try {
      await catalogAdmin.fees.remove(deleting.id);
      toast.success('Tarif supprimé');
      setDeleting(null);
      fees.reload();
    } catch (e) {
      toast.error('Suppression impossible', errorMessage(e));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <SectionTitle title="Tarifs" count={fees.loading ? undefined : fees.data.length} onAdd={() => setEditing('new')} addLabel="Nouveau tarif" />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex rounded-xl bg-slate-100 p-1" role="tablist" aria-label="Filtrer par statut">
          {FILTERS.map(f => (
            <button key={f.value} role="tab" aria-selected={status === f.value} onClick={() => setStatus(f.value)}
              className={cn('rounded-lg px-3 py-1 text-xs font-semibold transition',
                status === f.value ? 'bg-white text-navy-900 shadow-sm' : 'text-slate-600 hover:text-navy-900')}>
              {f.label}
            </button>
          ))}
        </div>
        {!fees.loading && <p className="text-xs text-slate-500"><Eye className="mr-1 inline h-3.5 w-3.5" />{visibleCount} tarif(s) visible(s) publiquement</p>}
      </div>

      {fees.loading ? <SkeletonRows rows={3} /> : fees.error ? (
        <ErrorState message={fees.error} onRetry={fees.reload} />
      ) : !fees.data.length ? (
        <Card><EmptyState icon={Wallet} title={status ? 'Aucun tarif avec ce statut' : 'Aucun tarif pour cette formation'}
          description="Ajoutez un tarif officiel, puis publiez-le pour le rendre visible."
          action={<Button size="sm" icon={Plus} onClick={() => setEditing('new')}>Nouveau tarif</Button>} /></Card>
      ) : (
        <div className="space-y-3">
          {fees.data.map(fee => {
            const vis = visibility(fee);
            const busy = busyId === fee.id;
            return (
              <Card key={fee.id} className="p-4">
                <div className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <h4 className="text-sm font-bold text-navy-900">{fee.category}</h4>
                      <Badge tone={STATUS_TONES[fee.status]}>{FEE_STATUS_LABELS[fee.status]}</Badge>
                      <Badge tone={vis.tone}>{vis.visible ? <Eye className="h-3 w-3" /> : <EyeOff className="h-3 w-3" />}{vis.label}</Badge>
                    </div>
                    <p className="text-lg font-extrabold text-navy-900">
                      {formatAmount(fee.amount, fee.currency)}
                      {fee.period && <span className="text-sm font-medium text-slate-500"> / {fee.period}</span>}
                      {fee.academic_year && <span className="ml-2 text-xs font-medium text-slate-500">({fee.academic_year})</span>}
                    </p>
                    <p className="text-xs text-slate-500">{validityLabel(fee)}</p>
                    {(fee.payment_terms || fee.installments_count || fee.payment_schedule?.length) && (
                      <div className="mt-2 rounded-xl bg-slate-50 p-2 text-xs text-slate-600">
                        {fee.installments_count && <p className="font-semibold">{fee.installments_count} versement(s)</p>}
                        {fee.payment_terms && <p>{fee.payment_terms}</p>}
                        {!!fee.payment_schedule?.length && (
                          <ul className="mt-1 space-y-0.5">
                            {fee.payment_schedule.map((i, idx) => (
                              <li key={idx}>
                                • {i.label} : {i.percentage ? `${Number(i.percentage)} %` : formatAmount(i.amount, fee.currency)}
                                {i.due_date && ` — avant le ${formatDate(i.due_date)}`}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                    {fee.notes && <p className="text-[11px] italic text-slate-400">{fee.notes}</p>}
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 md:justify-end">
                    {fee.status !== 'published' && (
                      <Button size="sm" variant="success" icon={Send} loading={busy} onClick={() => changeStatus(fee, 'published')}>Publier</Button>
                    )}
                    {fee.status === 'published' && (
                      <Button size="sm" variant="secondary" icon={Archive} loading={busy} onClick={() => changeStatus(fee, 'archived')}>Archiver</Button>
                    )}
                    {fee.status !== 'draft' && (
                      <Button size="sm" variant="ghost" icon={Undo2} disabled={busy} onClick={() => changeStatus(fee, 'draft')}>Brouillon</Button>
                    )}
                    <IconButton icon={Pencil} label="Modifier" onClick={() => setEditing(fee)} />
                    <IconButton icon={Trash2} label={fee.status === 'published' ? 'Archivez le tarif avant de le supprimer' : 'Supprimer'}
                      tone="danger" disabled={fee.status === 'published'} className="disabled:cursor-not-allowed disabled:opacity-40"
                      onClick={() => setDeleting(fee)} />
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <FeeFormModal open={!!editing} fee={editing === 'new' ? null : editing} programId={programId}
        onClose={() => setEditing(null)} onSaved={() => { setEditing(null); fees.reload(); }} />
      <ConfirmDialog open={!!deleting} title="Supprimer ce tarif ?" confirmLabel="Supprimer" loading={busyId === deleting?.id}
        message={<>Le tarif <strong>« {deleting?.category} »</strong> sera définitivement supprimé.</>}
        onConfirm={remove} onCancel={() => setDeleting(null)} />
    </div>
  );
};
