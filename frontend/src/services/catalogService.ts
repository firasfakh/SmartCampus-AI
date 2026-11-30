// SmartCampus AI — Catalogue académique, lecture publique (SA-20 / SA-21).
import { useEffect, useState } from 'react';
import { api } from './api';
import { OFFICIAL_PROGRAMS } from '../data/officialPrograms';
import { Institution, Program } from '../types';
import type { Fee } from './catalogAdminService';

export interface ApiProgram {
  id: number;
  institution_id?: number;
  institution_code: Institution;
  institution_name: string;
  program_code: string;
  program_name: string;
  program_type: string;
  program_domain: string | null;
  teaching_language?: string | null;
  program_duration: string | null;
  total_credits?: number | null;
  program_description: string | null;
  tuition?: Fee | null;
}

export interface ApiProgramDetail extends ApiProgram {
  admission_requirements: {
    id: number;
    required_diploma: string | null;
    admission_process: string | null;
    required_documents: string | null;
    additional_conditions: string | null;
  }[];
  /** Uniquement les tarifs publiés ET en cours de validité. */
  fees: Fee[];
  careers: { id: number; job_title: string; industry: string | null }[];
  specializations: { id: number; name: string; description: string | null }[];
}

const LEVELS: Record<string, Program['level']> = {
  Master: 'Master',
  Licence: 'Licence',
  'Cycle ingénieur': 'Ingénieur',
  'Cycle préparatoire': 'Licence',
};

/**
 * Les données de l'API priment ; le fichier local ne complète que des champs d'affichage
 * (points forts, débouchés résumés). Le TARIF ne vient jamais du fichier local : seul un
 * tarif publié et valide renvoyé par l'API est affiché (SA-21).
 */
function toProgram(p: ApiProgram): Program {
  const local = OFFICIAL_PROGRAMS.find(o => o.code === p.program_code);
  const description = (p.program_description || local?.description || '').split('\nPoints forts')[0];
  return {
    id: local?.id || p.program_code.toLowerCase(),
    apiId: p.id,
    name: p.program_name,
    shortName: local?.shortName || p.program_name,
    code: p.program_code,
    institution: p.institution_code,
    level: LEVELS[p.program_type] || local?.level || 'Licence',
    duration: p.program_duration || local?.duration || '',
    description,
    prerequisites: local?.prerequisites || [],
    careerOpportunities: local?.careerOpportunities || [],
    curriculumHighlights: local?.curriculumHighlights || [],
    tuitionPerYearTND: p.tuition?.amount ? Number(p.tuition.amount) : null,
    tuitionCurrency: p.tuition?.currency || undefined,
    featured: local?.featured,
  };
}

/** Hors ligne, aucun tarif ne peut être garanti officiel : on ne l'affiche pas. */
const OFFLINE_PROGRAMS: Program[] = OFFICIAL_PROGRAMS.map(p => ({ ...p, tuitionPerYearTND: null }));

export type CatalogSource = 'loading' | 'api' | 'offline';

/** Formations depuis l'API ; repli sur les données locales (sans tarifs) si le backend est indisponible. */
export function useCatalogPrograms(): { programs: Program[]; source: CatalogSource } {
  const [programs, setPrograms] = useState<Program[]>(OFFLINE_PROGRAMS);
  const [source, setSource] = useState<CatalogSource>('loading');

  useEffect(() => {
    let cancelled = false;
    api.get<ApiProgram[]>('/catalog/programs')
      .then(rows => {
        if (cancelled) return;
        if (rows.length === 0) {
          setSource('offline');
          return;
        }
        setPrograms(rows.map(toProgram));
        setSource('api');
      })
      .catch(() => !cancelled && setSource('offline'));
    return () => { cancelled = true; };
  }, []);

  return { programs, source };
}

export const catalogService = {
  getProgramDetail: (programId: number) => api.get<ApiProgramDetail>(`/catalog/programs/${programId}`),
};

const NUMBER = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 3 });

export function formatAmount(amount: string | number | null | undefined, currency?: string | null): string {
  if (amount === null || amount === undefined || amount === '') return 'Montant à confirmer';
  return `${NUMBER.format(Number(amount))} ${currency || ''}`.trim();
}

/** Libellé du tarif annuel d'une formation (« Tarif non publié » sans tarif officiel). */
export function formatTuition(program: Program, suffix = ' / an'): string {
  if (program.tuitionPerYearTND === null) return 'Tarif non publié';
  return `${formatAmount(program.tuitionPerYearTND, program.tuitionCurrency || 'TND')}${suffix}`;
}
