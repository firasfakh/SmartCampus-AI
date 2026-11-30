// SmartCampus AI — Gestion du catalogue (SA-20 / SA-21).
//
// Client typé des routes /catalog/* d'écriture. Les autorisations (rôle et
// établissement) sont vérifiées par le backend : l'interface ne fait que masquer
// ce qui n'est pas accessible.
import { api } from './api';
import type { ApiProgram } from './catalogService';

export type FeeStatus = 'draft' | 'published' | 'archived';

export interface Installment {
  label: string;
  due_date: string | null;
  amount: string | null;
  percentage: string | null;
}

export interface Fee {
  id: number;
  program_id: number;
  category: string;
  amount: string | null;
  currency: string | null;
  period: string | null;
  academic_year: string | null;
  status: FeeStatus;
  notes: string | null;
  valid_from: string | null;
  valid_until: string | null;
  payment_terms: string | null;
  installments_count: number | null;
  payment_schedule: Installment[] | null;
  is_currently_valid: boolean;
}

export interface Specialization {
  id: number; program_id: number; specialization_name: string;
  specialization_description: string | null; curriculum_count: number;
}
export interface Curriculum {
  id: number; specialization_id: number; curriculum_academic_year: string | null;
  program_id: number | null; specialization_name: string | null; semester_count: number;
}
export interface Semester {
  id: number; curriculum_id: number; semester_number: number; semester_label: string | null; module_count: number;
}
export interface Module {
  id: number; semester_id: number; module_name: string; module_description: string | null; subject_count: number;
}
export interface Subject {
  id: number; module_id: number; subject_name: string;
  subject_credits: string | null; subject_coefficient: string | null;
  lecture_hours: string | null; practical_hours: string | null; lab_hours: string | null;
}
export interface AdmissionRequirement {
  id: number; program_id: number; required_diploma: string | null; admission_process: string | null;
  required_documents: string | null; additional_conditions: string | null;
}
export interface Institution { id: number; institution_code: string; institution_name: string; program_count: number; }

type Params = Record<string, string | number | undefined | null>;

function query(params: Params = {}): string {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') search.set(k, String(v));
  });
  const text = search.toString();
  return text ? `?${text}` : '';
}

/** CRUD générique d'une ressource /catalog/<path>. */
function resource<T>(path: string) {
  return {
    list: (params?: Params) => api.get<T[]>(`/catalog/${path}${query(params)}`),
    get: (id: number) => api.get<T>(`/catalog/${path}/${id}`),
    create: (body: Record<string, unknown>) => api.post<T>(`/catalog/${path}`, body),
    update: (id: number, body: Record<string, unknown>) => api.patch<T>(`/catalog/${path}/${id}`, body),
    remove: (id: number) => api.delete<void>(`/catalog/${path}/${id}`),
  };
}

export const catalogAdmin = {
  institutions: () => api.get<Institution[]>('/catalog/institutions'),
  programs: resource<ApiProgram>('programs'),
  specializations: resource<Specialization>('specializations'),
  curricula: resource<Curriculum>('curricula'),
  semesters: resource<Semester>('semesters'),
  modules: resource<Module>('modules'),
  subjects: resource<Subject>('subjects'),
  admissions: resource<AdmissionRequirement>('admission-requirements'),
  fees: {
    ...resource<Fee>('fees'),
    /** Tous statuts, limité par le backend à l'établissement du responsable. */
    manage: (params?: Params) => api.get<Fee[]>(`/catalog/fees/manage${query(params)}`),
    setStatus: (id: number, status: FeeStatus) => api.patch<Fee>(`/catalog/fees/${id}/status`, { status }),
  },
};

export const FEE_STATUS_LABELS: Record<FeeStatus, string> = {
  draft: 'Brouillon',
  published: 'Publié',
  archived: 'Archivé',
};
