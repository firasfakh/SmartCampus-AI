// SmartCampus AI — Gestion du catalogue (SA-19 / SA-20 / SA-21).
//
// Responsable académique : formations de SON établissement uniquement.
// Administrateur : tous les établissements.
// Le backend revérifie chaque écriture (rôle + établissement sur toute la chaîne).
import React, { useMemo, useState } from 'react';
import {
  BookOpen, ClipboardCheck, Info, Layers, Library, Pencil, Plus, Search, Trash2, Wallet,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { useToast } from '../../context/ToastContext';
import { errorMessage } from '../../services/api';
import { ApiProgram } from '../../services/catalogService';
import { catalogAdmin } from '../../services/catalogAdminService';
import {
  Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, PageHeader, SkeletonRows, inputClass,
} from '../../components/ui';
import { cn } from '../../lib/cn';
import { EntityFormModal } from './shared';
import {
  FieldDef, FormValues, toPayload, toValues, useAsyncData,
} from './catalogForm';
import { StructureTab } from './StructureTab';
import { AdmissionTab } from './AdmissionTab';
import { FeesTab } from './FeesTab';

type Tab = 'info' | 'structure' | 'admission' | 'fees';

const TABS: { id: Tab; label: string; icon: typeof Info }[] = [
  { id: 'info', label: 'Informations', icon: Info },
  { id: 'structure', label: 'Structure pédagogique', icon: Layers },
  { id: 'admission', label: 'Admission', icon: ClipboardCheck },
  { id: 'fees', label: 'Tarifs', icon: Wallet },
];

const PROGRAM_TYPES = ['Cycle préparatoire', 'Cycle ingénieur', 'Licence', 'Master'];

const PROGRAM_FIELDS: FieldDef[] = [
  { name: 'program_name', label: 'Intitulé de la formation', required: true, wide: true },
  { name: 'program_type', label: 'Type', type: 'select', required: true,
    options: PROGRAM_TYPES.map(t => ({ value: t, label: t })) },
  { name: 'program_domain', label: 'Domaine', placeholder: 'ex. Informatique & IA' },
  { name: 'teaching_language', label: "Langue d'enseignement", placeholder: 'ex. Français' },
  { name: 'program_duration', label: 'Durée', placeholder: 'ex. 3 ans' },
  { name: 'total_credits', label: 'Crédits totaux', type: 'number', min: 0 },
  { name: 'program_description', label: 'Description', type: 'textarea' },
];

const CREATE_FIELDS: FieldDef[] = [
  { name: 'program_code', label: 'Code unique', required: true, placeholder: 'ex. IIT-MAST-IA',
    hint: 'Converti en majuscules ; doit être unique.' },
  ...PROGRAM_FIELDS,
];

const InfoTab: React.FC<{ program: ApiProgram; onEdit: () => void; onDelete: () => void }> = ({ program, onEdit, onDelete }) => (
  <div className="space-y-4">
    <Card className="p-5">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-xs font-bold uppercase tracking-wider text-slate-400">Fiche formation</p>
          <h3 className="text-lg font-bold text-navy-900">{program.program_name}</h3>
        </div>
        <Button size="sm" variant="secondary" icon={Pencil} onClick={onEdit}>Modifier</Button>
      </div>
      <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {[
          ['Code', program.program_code],
          ['Établissement', `${program.institution_code} — ${program.institution_name}`],
          ['Type', program.program_type],
          ['Domaine', program.program_domain],
          ["Langue d'enseignement", program.teaching_language],
          ['Durée', program.program_duration],
          ['Crédits totaux', program.total_credits ?? null],
        ].map(([label, value]) => (
          <div key={label as string}>
            <dt className="text-[11px] font-semibold uppercase text-slate-400">{label}</dt>
            <dd className="font-medium text-slate-800">{value ?? <span className="text-slate-400">Non renseigné</span>}</dd>
          </div>
        ))}
      </dl>
      {program.program_description && (
        <div className="mt-4 border-t border-slate-100 pt-4">
          <p className="text-[11px] font-semibold uppercase text-slate-400">Description</p>
          <p className="whitespace-pre-line text-sm text-slate-700">{program.program_description}</p>
        </div>
      )}
    </Card>
    <Card className="border-red-100 p-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-sm font-bold text-red-700">Supprimer la formation</p>
          <p className="text-xs text-slate-500">Impossible tant que des spécialités, tarifs, conditions ou dossiers y sont rattachés.</p>
        </div>
        <Button variant="danger" size="sm" icon={Trash2} onClick={onDelete}>Supprimer</Button>
      </div>
    </Card>
  </div>
);

export const CatalogManagementPage: React.FC = () => {
  const { user, role } = useAuth();
  const toast = useToast();
  // Responsable : établissement imposé par son rattachement ; admin : choix libre.
  const fixedInstitution = role === 'academic_iit' ? 'IIT' : role === 'academic_isb' ? 'ISB' : null;
  const [institutionFilter, setInstitutionFilter] = useState<string>('');
  const institution = fixedInstitution || institutionFilter;

  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>('info');
  const [form, setForm] = useState<'create' | 'edit' | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const institutions = useAsyncData(() => catalogAdmin.institutions(), [], []);
  const programs = useAsyncData(
    () => catalogAdmin.programs.list({ institution: institution || undefined }),
    [institution], [] as ApiProgram[],
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return programs.data.filter(p => !q || [p.program_name, p.program_code, p.program_domain || '']
      .some(v => v.toLowerCase().includes(q)));
  }, [programs.data, search]);

  const selected = programs.data.find(p => p.id === selectedId) || null;

  const createFields: FieldDef[] = useMemo(() => fixedInstitution ? CREATE_FIELDS : [
    { name: 'institution_code', label: 'Établissement', type: 'select', required: true,
      options: institutions.data.map(i => ({ value: i.institution_code, label: `${i.institution_code} — ${i.institution_name}` })) },
    ...CREATE_FIELDS,
  ], [fixedInstitution, institutions.data]);

  const saveProgram = async (values: FormValues) => {
    if (form === 'edit' && selected) {
      await catalogAdmin.programs.update(selected.id, toPayload(PROGRAM_FIELDS, values));
      toast.success('Formation mise à jour');
    } else {
      const code = fixedInstitution || values.institution_code;
      const inst = institutions.data.find(i => i.institution_code === code);
      if (!inst) throw new Error('Établissement introuvable.');
      const created = await catalogAdmin.programs.create({
        ...toPayload(CREATE_FIELDS, values), institution_id: inst.id,
      });
      toast.success('Formation créée', 'Complétez maintenant sa structure, ses conditions et ses tarifs.');
      setSelectedId(created.id);
      setTab('structure');
    }
    setForm(null);
    programs.reload();
  };

  const deleteProgram = async () => {
    if (!selected) return;
    setDeleting(true);
    try {
      await catalogAdmin.programs.remove(selected.id);
      toast.success('Formation supprimée');
      setSelectedId(null);
      setConfirmDelete(false);
      programs.reload();
    } catch (e) {
      toast.error('Suppression impossible', errorMessage(e));
    } finally {
      setDeleting(false);
    }
  };

  const institutionLabel = fixedInstitution
    ? (user?.institution || fixedInstitution)
    : institutionFilter || 'tous les établissements';

  return (
    <div className="min-h-screen bg-slate-50 px-4 py-8 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <PageHeader
          eyebrow={<><Library className="h-4 w-4" /> Gestion du catalogue · {institutionLabel}</>}
          title="Formations, programmes et tarifs"
          description="Ajoutez et mettez à jour les formations, leur structure pédagogique, les conditions d'admission et les tarifs officiels utilisés par les candidats et l'assistant IA."
          actions={<Button icon={Plus} onClick={() => setForm('create')} disabled={!institutions.data.length}>Nouvelle formation</Button>}
        />

        <div className="grid gap-6 lg:grid-cols-[20rem_1fr]">
          {/* Liste des formations */}
          <aside className="space-y-3" aria-label="Formations">
            <Card className="space-y-3 p-3">
              {!fixedInstitution && (
                <div className="flex rounded-xl bg-slate-100 p-1" role="tablist" aria-label="Établissement">
                  {['', ...institutions.data.map(i => i.institution_code)].map(code => (
                    <button key={code || 'all'} role="tab" aria-selected={institutionFilter === code}
                      onClick={() => { setInstitutionFilter(code); setSelectedId(null); }}
                      className={cn('flex-1 rounded-lg px-2 py-1 text-xs font-semibold transition',
                        institutionFilter === code ? 'bg-white text-navy-900 shadow-sm' : 'text-slate-600 hover:text-navy-900')}>
                      {code || 'Tous'}
                    </button>
                  ))}
                </div>
              )}
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Rechercher une formation"
                  aria-label="Rechercher une formation" className={cn(inputClass, 'pl-9')} />
              </div>
            </Card>
            <Card className="max-h-[32rem] overflow-y-auto p-2 lg:max-h-[calc(100vh-16rem)]">
              {programs.loading ? <SkeletonRows rows={5} /> : programs.error ? (
                <ErrorState message={programs.error} onRetry={programs.reload} />
              ) : !filtered.length ? (
                <EmptyState compact icon={BookOpen} title={search ? 'Aucune formation trouvée' : 'Aucune formation'} />
              ) : (
                <ul className="space-y-1">
                  {filtered.map(p => (
                    <li key={p.id}>
                      <button onClick={() => { setSelectedId(p.id); }}
                        aria-current={p.id === selectedId ? 'true' : undefined}
                        className={cn('w-full rounded-xl px-3 py-2.5 text-left transition',
                          p.id === selectedId ? 'bg-navy-900 text-white' : 'hover:bg-slate-50')}>
                        <span className="flex items-center justify-between gap-2">
                          <span className={cn('truncate text-sm font-semibold', p.id === selectedId ? 'text-white' : 'text-navy-900')}>
                            {p.program_name}
                          </span>
                          <Badge tone={p.institution_code === 'IIT' ? 'sky' : 'teal'} className="shrink-0">{p.institution_code}</Badge>
                        </span>
                        <span className={cn('block truncate text-[11px]', p.id === selectedId ? 'text-slate-300' : 'text-slate-500')}>
                          {p.program_code} · {p.program_type}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </aside>

          {/* Détail de la formation sélectionnée */}
          <section className="min-w-0 space-y-4" aria-label="Détail de la formation">
            {!selected ? (
              <Card>
                <EmptyState icon={Library} title="Sélectionnez une formation"
                  description="Choisissez une formation dans la liste pour gérer ses spécialités, programmes pédagogiques, matières, conditions d'admission et tarifs." />
              </Card>
            ) : (
              <>
                <div className="flex flex-col gap-1">
                  <p className="text-xs font-semibold text-slate-500">{selected.program_code} · {selected.institution_name}</p>
                  <h2 className="text-xl font-extrabold text-navy-900">{selected.program_name}</h2>
                </div>
                <div className="-mx-1 overflow-x-auto px-1">
                  <div className="flex min-w-max gap-1 border-b border-slate-200" role="tablist" aria-label="Sections de la formation">
                    {TABS.map(t => (
                      <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
                        className={cn('-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-semibold transition',
                          tab === t.id ? 'border-sky-600 text-navy-900' : 'border-transparent text-slate-500 hover:text-navy-900')}>
                        <t.icon className="h-4 w-4" /> {t.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div role="tabpanel">
                  {tab === 'info' && <InfoTab program={selected} onEdit={() => setForm('edit')} onDelete={() => setConfirmDelete(true)} />}
                  {tab === 'structure' && <StructureTab key={selected.id} programId={selected.id} />}
                  {tab === 'admission' && <AdmissionTab programId={selected.id} />}
                  {tab === 'fees' && <FeesTab programId={selected.id} />}
                </div>
              </>
            )}
          </section>
        </div>
      </div>

      <EntityFormModal
        open={!!form}
        title={form === 'edit' ? 'Modifier la formation' : 'Nouvelle formation'}
        fields={form === 'edit' ? PROGRAM_FIELDS : createFields}
        initial={form === 'edit' ? toValues(PROGRAM_FIELDS, selected) : {
          ...toValues(createFields, null), program_type: PROGRAM_TYPES[0], institution_code: institutionFilter || institutions.data[0]?.institution_code || '',
        }}
        submitLabel={form === 'edit' ? 'Enregistrer' : 'Créer la formation'}
        onSubmit={saveProgram}
        onClose={() => setForm(null)}
      />
      <ConfirmDialog open={confirmDelete} title="Supprimer cette formation ?" confirmLabel="Supprimer" loading={deleting}
        message={<>La formation <strong>« {selected?.program_name} »</strong> sera supprimée si aucune donnée n'y est rattachée.</>}
        onConfirm={deleteProgram} onCancel={() => setConfirmDelete(false)} />
    </div>
  );
};
