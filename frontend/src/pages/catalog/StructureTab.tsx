// SA-20 — Structure pédagogique : spécialités > programmes > semestres > modules > matières.
import React, { useState } from 'react';
import { ChevronRight, Layers, Pencil, Search, Trash2 } from 'lucide-react';
import {
  Curriculum, Module, Semester, Specialization, Subject, catalogAdmin,
} from '../../services/catalogAdminService';
import { errorMessage } from '../../services/api';
import { useToast } from '../../context/ToastContext';
import {
  Card, ConfirmDialog, EmptyState, ErrorState, IconButton, SkeletonRows, inputClass,
} from '../../components/ui';
import { cn } from '../../lib/cn';
import { EntityFormModal, SectionTitle } from './shared';
import {
  ACADEMIC_YEAR_PATTERN, FieldDef, FormValues, decimal, toPayload, toValues, useAsyncData,
} from './catalogForm';

const SPEC_FIELDS: FieldDef[] = [
  { name: 'specialization_name', label: 'Nom de la spécialité', required: true, placeholder: 'ex. Génie logiciel' },
  { name: 'specialization_description', label: 'Description', type: 'textarea' },
];
const CURR_FIELDS: FieldDef[] = [
  { name: 'curriculum_academic_year', label: 'Année universitaire', placeholder: '2026-2027',
    pattern: ACADEMIC_YEAR_PATTERN, hint: 'Laisser vide pour un programme sans année précise.' },
];
const SEM_FIELDS: FieldDef[] = [
  { name: 'semester_number', label: 'Numéro du semestre', type: 'number', required: true, min: 1, max: 20 },
  { name: 'semester_label', label: 'Libellé', placeholder: 'ex. Semestre 1 — Tronc commun' },
];
const MOD_FIELDS: FieldDef[] = [
  { name: 'module_name', label: 'Nom du module', required: true, placeholder: 'ex. Algorithmique' },
  { name: 'module_description', label: 'Description', type: 'textarea' },
];
const SUBJ_FIELDS: FieldDef[] = [
  { name: 'subject_name', label: 'Nom de la matière', required: true, wide: true },
  { name: 'subject_credits', label: 'Crédits (ECTS)', type: 'number', min: 0, max: 999.99 },
  { name: 'subject_coefficient', label: 'Coefficient', type: 'number', min: 0.001, hint: 'Strictement positif.' },
  { name: 'lecture_hours', label: 'Heures de cours', type: 'number', min: 0 },
  { name: 'practical_hours', label: 'Heures de TD', type: 'number', min: 0 },
  { name: 'lab_hours', label: 'Heures de TP', type: 'number', min: 0 },
];

type Kind = 'specializations' | 'curricula' | 'semesters' | 'modules' | 'subjects';

const KIND_META: Record<Kind, { fields: FieldDef[]; singular: string; parentKey: string; created: string; updated: string }> = {
  specializations: { fields: SPEC_FIELDS, singular: 'spécialité', parentKey: 'program_id',
    created: 'La spécialité a été créée.', updated: 'La spécialité a été mise à jour.' },
  curricula: { fields: CURR_FIELDS, singular: 'programme pédagogique', parentKey: 'specialization_id',
    created: 'Le programme pédagogique a été créé.', updated: 'Le programme pédagogique a été mis à jour.' },
  semesters: { fields: SEM_FIELDS, singular: 'semestre', parentKey: 'curriculum_id',
    created: 'Le semestre a été créé.', updated: 'Le semestre a été mis à jour.' },
  modules: { fields: MOD_FIELDS, singular: 'module', parentKey: 'semester_id',
    created: 'Le module a été créé.', updated: 'Le module a été mis à jour.' },
  subjects: { fields: SUBJ_FIELDS, singular: 'matière', parentKey: 'module_id',
    created: 'La matière a été créée.', updated: 'La matière a été mise à jour.' },
};

interface EditorState { kind: Kind; parentId: number; item?: { id: number } & object }
interface DeleteState { kind: Kind; id: number; label: string }

interface ColumnProps<T extends { id: number }> {
  title: string;
  items: T[];
  loading: boolean;
  error: string | null;
  selectedId: number | null;
  onSelect: (item: T) => void;
  primary: (item: T) => string;
  secondary: (item: T) => string;
  emptyText: string;
  onAdd?: () => void;
  addDisabledReason?: string;
  onEdit: (item: T) => void;
  onDelete: (item: T) => void;
  onRetry: () => void;
  toolbar?: React.ReactNode;
}

function Column<T extends { id: number }>(props: ColumnProps<T>) {
  const { title, items, loading, error, selectedId, onSelect, primary, secondary, emptyText,
    onAdd, addDisabledReason, onEdit, onDelete, onRetry, toolbar } = props;
  return (
    <Card className="flex min-h-[16rem] flex-col p-3">
      <SectionTitle title={title} count={loading ? undefined : items.length} onAdd={onAdd}
        addDisabledReason={addDisabledReason} />
      {toolbar && <div className="mt-2">{toolbar}</div>}
      <div className="mt-2 flex-1 space-y-1.5">
        {addDisabledReason && !items.length ? (
          <p className="px-1 py-6 text-center text-xs text-slate-400">{addDisabledReason}</p>
        ) : loading ? (
          <SkeletonRows rows={3} />
        ) : error ? (
          <ErrorState message={error} onRetry={onRetry} />
        ) : !items.length ? (
          <EmptyState compact title={emptyText} />
        ) : items.map(item => {
          const selected = item.id === selectedId;
          return (
            <div key={item.id}
              className={cn('group flex items-center gap-1 rounded-xl border transition',
                selected ? 'border-sky-300 bg-sky-50' : 'border-slate-100 hover:border-slate-200 hover:bg-slate-50')}>
              <button onClick={() => onSelect(item)} className="min-w-0 flex-1 px-3 py-2 text-left" aria-pressed={selected}>
                <span className="block truncate text-sm font-semibold text-navy-900">{primary(item)}</span>
                <span className="block truncate text-[11px] text-slate-500">{secondary(item)}</span>
              </button>
              <div className="flex shrink-0 items-center pr-1 opacity-100 lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100">
                <IconButton icon={Pencil} label="Modifier" onClick={() => onEdit(item)} />
                <IconButton icon={Trash2} label="Supprimer" tone="danger" onClick={() => onDelete(item)} />
              </div>
              <ChevronRight className={cn('mr-2 h-4 w-4 shrink-0', selected ? 'text-sky-500' : 'text-slate-300')} />
            </div>
          );
        })}
      </div>
    </Card>
  );
}

const plural = (n: number, word: string) => `${n} ${word}${n > 1 ? 's' : ''}`;

export const StructureTab: React.FC<{ programId: number }> = ({ programId }) => {
  const toast = useToast();
  const [spec, setSpec] = useState<Specialization | null>(null);
  const [curr, setCurr] = useState<Curriculum | null>(null);
  const [sem, setSem] = useState<Semester | null>(null);
  const [mod, setMod] = useState<Module | null>(null);
  const [yearFilter, setYearFilter] = useState('');
  const [moduleSearch, setModuleSearch] = useState('');
  const [subjectSearch, setSubjectSearch] = useState('');
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [deleting, setDeleting] = useState<DeleteState | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  // Changer de formation réinitialise la sélection (clé `programId` sur le composant parent).
  const specs = useAsyncData(() => catalogAdmin.specializations.list({ program_id: programId }), [programId], []);
  const curricula = useAsyncData(
    () => catalogAdmin.curricula.list({ specialization_id: spec?.id, academic_year: yearFilter || undefined }),
    [spec?.id, yearFilter], [], !!spec,
  );
  const semesters = useAsyncData(() => catalogAdmin.semesters.list({ curriculum_id: curr?.id }), [curr?.id], [], !!curr);
  const modules = useAsyncData(
    () => catalogAdmin.modules.list({ semester_id: sem?.id, search: moduleSearch || undefined }),
    [sem?.id, moduleSearch], [], !!sem,
  );
  const subjects = useAsyncData(
    () => catalogAdmin.subjects.list({ module_id: mod?.id, search: subjectSearch || undefined }),
    [mod?.id, subjectSearch], [], !!mod,
  );

  const reloadOf: Record<Kind, () => void> = {
    specializations: specs.reload, curricula: curricula.reload, semesters: semesters.reload,
    modules: modules.reload, subjects: subjects.reload,
  };
  const parentReload: Partial<Record<Kind, () => void>> = {
    curricula: specs.reload, semesters: curricula.reload, modules: semesters.reload, subjects: modules.reload,
  };

  const selectSpec = (s: Specialization) => { setSpec(s); setCurr(null); setSem(null); setMod(null); setYearFilter(''); };
  const selectCurr = (c: Curriculum) => { setCurr(c); setSem(null); setMod(null); };
  const selectSem = (s: Semester) => { setSem(s); setMod(null); setModuleSearch(''); };
  const selectMod = (m: Module) => { setMod(m); setSubjectSearch(''); };

  const save = async (values: FormValues) => {
    if (!editor) return;
    const { kind, parentId, item } = editor;
    const meta = KIND_META[kind];
    const body = toPayload(meta.fields, values);
    const api = catalogAdmin[kind];
    if (item) await api.update(item.id, body);
    else await api.create({ ...body, [meta.parentKey]: parentId });
    toast.success(item ? 'Modification enregistrée' : 'Élément ajouté', item ? meta.updated : meta.created);
    setEditor(null);
    reloadOf[kind]();
    parentReload[kind]?.();
  };

  const confirmDelete = async () => {
    if (!deleting) return;
    setDeleteBusy(true);
    try {
      await catalogAdmin[deleting.kind].remove(deleting.id);
      toast.success('Suppression effectuée', `« ${deleting.label} » a été supprimé(e).`);
      if (deleting.kind === 'specializations' && spec?.id === deleting.id) setSpec(null);
      if (deleting.kind === 'curricula' && curr?.id === deleting.id) setCurr(null);
      if (deleting.kind === 'semesters' && sem?.id === deleting.id) setSem(null);
      if (deleting.kind === 'modules' && mod?.id === deleting.id) setMod(null);
      reloadOf[deleting.kind]();
      parentReload[deleting.kind]?.();
      setDeleting(null);
    } catch (e) {
      toast.error('Suppression impossible', errorMessage(e));
    } finally {
      setDeleteBusy(false);
    }
  };

  const open = (kind: Kind, parentId: number, item?: { id: number } & object) => setEditor({ kind, parentId, item });
  const totals = subjects.data.reduce(
    (acc, s) => ({
      credits: acc.credits + Number(s.subject_credits || 0),
      hours: acc.hours + Number(s.lecture_hours || 0) + Number(s.practical_hours || 0) + Number(s.lab_hours || 0),
    }),
    { credits: 0, hours: 0 },
  );

  const editorMeta = editor ? KIND_META[editor.kind] : null;
  const searchBox = (value: string, onChange: (v: string) => void, label: string) => (
    <div className="relative">
      <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
      <input value={value} onChange={e => onChange(e.target.value)} placeholder={label} aria-label={label}
        className={cn(inputClass, 'py-1.5 pl-8 text-xs')} />
    </div>
  );

  return (
    <div className="space-y-4">
      {/* Fil d'Ariane de la sélection */}
      <nav aria-label="Sélection" className="flex flex-wrap items-center gap-1 text-xs text-slate-500">
        <Layers className="h-3.5 w-3.5 text-sky-600" />
        {[spec?.specialization_name, curr && (curr.curriculum_academic_year || 'Sans année'),
          sem && (sem.semester_label || `S${sem.semester_number}`), mod?.module_name]
          .filter(Boolean)
          .map((label, i, arr) => (
            <span key={i} className="flex items-center gap-1">
              <span className={i === arr.length - 1 ? 'font-semibold text-navy-900' : ''}>{label}</span>
              {i < arr.length - 1 && <ChevronRight className="h-3 w-3" />}
            </span>
          ))}
        {!spec && <span>Sélectionnez une spécialité pour parcourir son programme.</span>}
      </nav>

      <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-4">
        <Column<Specialization>
          title="Spécialités" items={specs.data} loading={specs.loading} error={specs.error} onRetry={specs.reload}
          selectedId={spec?.id ?? null} onSelect={selectSpec}
          primary={s => s.specialization_name} secondary={s => plural(s.curriculum_count, 'programme')}
          emptyText="Aucune spécialité" onAdd={() => open('specializations', programId)}
          onEdit={s => open('specializations', programId, s)}
          onDelete={s => setDeleting({ kind: 'specializations', id: s.id, label: s.specialization_name })}
        />
        <Column<Curriculum>
          title="Programmes pédagogiques" items={curricula.data} loading={curricula.loading} error={curricula.error}
          onRetry={curricula.reload} selectedId={curr?.id ?? null} onSelect={selectCurr}
          primary={c => c.curriculum_academic_year || 'Sans année universitaire'}
          secondary={c => plural(c.semester_count, 'semestre')}
          emptyText="Aucun programme" addDisabledReason={spec ? undefined : "Choisissez d'abord une spécialité."}
          onAdd={spec ? () => open('curricula', spec.id) : undefined}
          onEdit={c => open('curricula', c.specialization_id, c)}
          onDelete={c => setDeleting({ kind: 'curricula', id: c.id, label: c.curriculum_academic_year || 'Programme' })}
          toolbar={spec && (
            <input value={yearFilter} onChange={e => setYearFilter(e.target.value.trim())} placeholder="Filtrer : 2026-2027"
              aria-label="Filtrer par année universitaire" className={cn(inputClass, 'py-1.5 text-xs')} />
          )}
        />
        <Column<Semester>
          title="Semestres" items={semesters.data} loading={semesters.loading} error={semesters.error}
          onRetry={semesters.reload} selectedId={sem?.id ?? null} onSelect={selectSem}
          primary={s => s.semester_label || `Semestre ${s.semester_number}`}
          secondary={s => `S${s.semester_number} · ${plural(s.module_count, 'module')}`}
          emptyText="Aucun semestre" addDisabledReason={curr ? undefined : "Choisissez d'abord un programme."}
          onAdd={curr ? () => open('semesters', curr.id) : undefined}
          onEdit={s => open('semesters', s.curriculum_id, s)}
          onDelete={s => setDeleting({ kind: 'semesters', id: s.id, label: s.semester_label || `S${s.semester_number}` })}
        />
        <Column<Module>
          title="Modules" items={modules.data} loading={modules.loading} error={modules.error}
          onRetry={modules.reload} selectedId={mod?.id ?? null} onSelect={selectMod}
          primary={m => m.module_name} secondary={m => plural(m.subject_count, 'matière')}
          emptyText={moduleSearch ? 'Aucun module trouvé' : 'Aucun module'}
          addDisabledReason={sem ? undefined : "Choisissez d'abord un semestre."}
          onAdd={sem ? () => open('modules', sem.id) : undefined}
          onEdit={m => open('modules', m.semester_id, m)}
          onDelete={m => setDeleting({ kind: 'modules', id: m.id, label: m.module_name })}
          toolbar={sem && searchBox(moduleSearch, setModuleSearch, 'Rechercher un module')}
        />
      </div>

      {/* Matières du module sélectionné */}
      <Card className="p-4">
        <SectionTitle title={mod ? `Matières — ${mod.module_name}` : 'Matières'} count={mod && !subjects.loading ? subjects.data.length : undefined}
          onAdd={mod ? () => open('subjects', mod.id) : undefined} addLabel="Ajouter une matière" />
        {!mod ? (
          <EmptyState compact icon={Layers} title="Aucun module sélectionné"
            description="Choisissez un module pour afficher et gérer ses matières." />
        ) : (
          <div className="mt-3 space-y-3">
            <div className="max-w-xs">{searchBox(subjectSearch, setSubjectSearch, 'Rechercher une matière par nom')}</div>
            {subjects.loading ? <SkeletonRows rows={3} /> : subjects.error ? (
              <ErrorState message={subjects.error} onRetry={subjects.reload} />
            ) : !subjects.data.length ? (
              <EmptyState compact title={subjectSearch ? 'Aucune matière trouvée' : 'Aucune matière dans ce module'} />
            ) : (
              <div className="overflow-x-auto rounded-xl border border-slate-100">
                <table className="min-w-full text-sm">
                  <thead className="bg-slate-50 text-left text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    <tr>
                      <th scope="col" className="px-3 py-2">Matière</th>
                      <th scope="col" className="px-3 py-2 text-right">Crédits</th>
                      <th scope="col" className="px-3 py-2 text-right">Coef.</th>
                      <th scope="col" className="px-3 py-2 text-right">Cours</th>
                      <th scope="col" className="px-3 py-2 text-right">TD</th>
                      <th scope="col" className="px-3 py-2 text-right">TP</th>
                      <th scope="col" className="px-3 py-2"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {subjects.data.map((s: Subject) => (
                      <tr key={s.id} className="hover:bg-slate-50">
                        <td className="px-3 py-2 font-medium text-navy-900">{s.subject_name}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{decimal(s.subject_credits)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{decimal(s.subject_coefficient)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{decimal(s.lecture_hours)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{decimal(s.practical_hours)}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{decimal(s.lab_hours)}</td>
                        <td className="whitespace-nowrap px-2 py-1 text-right">
                          <IconButton icon={Pencil} label={`Modifier ${s.subject_name}`} onClick={() => open('subjects', s.module_id, s)} />
                          <IconButton icon={Trash2} label={`Supprimer ${s.subject_name}`} tone="danger"
                            onClick={() => setDeleting({ kind: 'subjects', id: s.id, label: s.subject_name })} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot className="bg-slate-50 text-xs font-semibold text-slate-600">
                    <tr>
                      <td className="px-3 py-2">Total</td>
                      <td className="px-3 py-2 text-right tabular-nums">{decimal(String(totals.credits))}</td>
                      <td colSpan={4} className="px-3 py-2 text-right">{decimal(String(totals.hours))} h au total</td>
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </div>
        )}
      </Card>

      <EntityFormModal
        open={!!editor}
        title={editor ? `${editor.item ? 'Modifier' : 'Ajouter'} : ${editorMeta!.singular}` : ''}
        fields={editorMeta?.fields || []}
        initial={toValues(editorMeta?.fields || [], editor?.item)}
        submitLabel={editor?.item ? 'Enregistrer' : 'Ajouter'}
        onSubmit={save}
        onClose={() => setEditor(null)}
      />
      <ConfirmDialog
        open={!!deleting}
        title="Confirmer la suppression"
        message={<>Supprimer définitivement <strong>« {deleting?.label} »</strong> ? Un élément qui contient encore des éléments rattachés ne peut pas être supprimé.</>}
        confirmLabel="Supprimer"
        loading={deleteBusy}
        onConfirm={confirmDelete}
        onCancel={() => setDeleting(null)}
      />
    </div>
  );
};
