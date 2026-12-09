// SA-20 / SA-21 — Conditions d'admission d'une formation.
import React, { useState } from 'react';
import { ClipboardCheck, Pencil, Plus, Trash2 } from 'lucide-react';
import { AdmissionRequirement, catalogAdmin } from '../../services/catalogAdminService';
import { errorMessage } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import { Button, Card, ConfirmDialog, EmptyState, ErrorState, IconButton, SkeletonRows } from '../../components/ui';
import { EntityFormModal, SectionTitle } from './shared';
import {
  FieldDef, FormValues, toPayload, toValues, useAsyncData,
} from './catalogForm';

const FIELDS: FieldDef[] = [
  { name: 'required_diploma', label: 'Diplôme requis', type: 'textarea', placeholder: 'ex. Baccalauréat section Mathématiques' },
  { name: 'admission_process', label: "Procédure d'admission", type: 'textarea', placeholder: 'ex. Étude du dossier puis entretien' },
  { name: 'required_documents', label: 'Pièces à fournir', type: 'textarea' },
  { name: 'additional_conditions', label: 'Conditions complémentaires', type: 'textarea' },
];

const LABELS: Record<string, string> = Object.fromEntries(FIELDS.map(f => [f.name, f.label]));

export const AdmissionTab: React.FC<{ programId: number }> = ({ programId }) => {
  const toast = useToast();
  const list = useAsyncData(() => catalogAdmin.admissions.list({ program_id: programId }), [programId], []);
  const [editing, setEditing] = useState<AdmissionRequirement | 'new' | null>(null);
  const [deleting, setDeleting] = useState<AdmissionRequirement | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async (values: FormValues) => {
    const body = toPayload(FIELDS, values);
    if (!Object.values(body).some(Boolean)) {
      throw new Error('Renseignez au moins un champ (diplôme, procédure, pièces ou conditions).');
    }
    if (editing === 'new') await catalogAdmin.admissions.create({ ...body, program_id: programId });
    else if (editing) await catalogAdmin.admissions.update(editing.id, body);
    toast.success("Conditions d'admission enregistrées");
    setEditing(null);
    list.reload();
  };

  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      await catalogAdmin.admissions.remove(deleting.id);
      toast.success("Conditions d'admission supprimées");
      setDeleting(null);
      list.reload();
    } catch (e) {
      toast.error('Suppression impossible', errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <SectionTitle title="Conditions d'admission" count={list.loading ? undefined : list.data.length}
        onAdd={() => setEditing('new')} addLabel="Ajouter des conditions" />
      {list.loading ? <SkeletonRows rows={2} /> : list.error ? (
        <ErrorState message={list.error} onRetry={list.reload} />
      ) : !list.data.length ? (
        <Card><EmptyState icon={ClipboardCheck} title="Aucune condition d'admission"
          description="Les candidats et l'assistant IA n'auront aucune information sur l'accès à cette formation."
          action={<Button size="sm" icon={Plus} onClick={() => setEditing('new')}>Ajouter des conditions</Button>} /></Card>
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {list.data.map((req, index) => (
            <Card key={req.id} className="p-4">
              <div className="mb-2 flex items-start justify-between gap-2">
                <p className="text-xs font-bold uppercase tracking-wider text-sky-700">Conditions n° {index + 1}</p>
                <div className="flex">
                  <IconButton icon={Pencil} label="Modifier" onClick={() => setEditing(req)} />
                  <IconButton icon={Trash2} label="Supprimer" tone="danger" onClick={() => setDeleting(req)} />
                </div>
              </div>
              <dl className="space-y-2 text-sm">
                {FIELDS.map(f => {
                  const value = req[f.name as keyof AdmissionRequirement];
                  return value ? (
                    <div key={f.name}>
                      <dt className="text-[11px] font-semibold uppercase text-slate-400">{LABELS[f.name]}</dt>
                      <dd className="whitespace-pre-line text-slate-700">{value}</dd>
                    </div>
                  ) : null;
                })}
              </dl>
            </Card>
          ))}
        </div>
      )}

      <EntityFormModal
        open={!!editing}
        title={editing === 'new' ? "Ajouter des conditions d'admission" : "Modifier les conditions d'admission"}
        description="Au moins un champ doit être renseigné."
        fields={FIELDS}
        initial={toValues(FIELDS, editing === 'new' ? null : editing)}
        onSubmit={save}
        onClose={() => setEditing(null)}
      />
      <ConfirmDialog open={!!deleting} title="Supprimer ces conditions ?" confirmLabel="Supprimer" loading={busy}
        message="Ces conditions ne seront plus proposées aux candidats ni à l'assistant IA."
        onConfirm={remove} onCancel={() => setDeleting(null)} />
    </div>
  );
};
