// SmartCampus AI — Logique commune de la gestion du catalogue (hors composants).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { errorMessage } from '../../services/api';

// ------------------------------------------------------------------ chargement asynchrone

export interface AsyncState<T> {
  data: T;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

/** Charge des données à chaque changement de `deps` ; ignore les réponses obsolètes. */
export function useAsyncData<T>(loader: () => Promise<T>, deps: unknown[], initial: T, enabled = true): AsyncState<T> {
  const [data, setData] = useState<T>(initial);
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  useLayoutEffect(() => { loaderRef.current = loader; });

  useEffect(() => {
    if (!enabled) {
      setData(initial);
      setLoading(false);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    loaderRef.current()
      .then(result => !cancelled && setData(result))
      .catch(e => !cancelled && setError(errorMessage(e, 'Chargement impossible.')))
      .finally(() => !cancelled && setLoading(false));
    return () => { cancelled = true; };
  }, [...deps, enabled, tick]); // eslint-disable-line react-hooks/exhaustive-deps

  const reload = useCallback(() => setTick(t => t + 1), []);
  return { data, loading, error, reload };
}

// ------------------------------------------------------------------ formulaire générique

export type FieldType = 'text' | 'textarea' | 'number' | 'select' | 'date';

export interface FieldDef {
  name: string;
  label: string;
  type?: FieldType;
  required?: boolean;
  placeholder?: string;
  hint?: string;
  options?: { value: string; label: string }[];
  min?: number;
  max?: number;
  step?: string;
  /** Contrôle de format côté interface (le backend revalide). */
  pattern?: { regex: RegExp; message: string };
  wide?: boolean;
}

export type FormValues = Record<string, string>;

export const ACADEMIC_YEAR_PATTERN = {
  regex: /^(\d{4})-(\d{4})$/,
  message: 'Format AAAA-AAAA (ex. 2026-2027).',
};

export function validate(fields: FieldDef[], values: FormValues): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const f of fields) {
    const raw = (values[f.name] ?? '').trim();
    if (!raw) {
      if (f.required) errors[f.name] = 'Champ obligatoire.';
      continue;
    }
    if (f.type === 'number') {
      const n = Number(raw.replace(',', '.'));
      if (Number.isNaN(n)) errors[f.name] = 'Nombre attendu.';
      else if (f.min !== undefined && n < f.min) errors[f.name] = `Valeur minimale : ${f.min}.`;
      else if (f.max !== undefined && n > f.max) errors[f.name] = `Valeur maximale : ${f.max}.`;
    }
    if (f.pattern && !f.pattern.regex.test(raw)) errors[f.name] = f.pattern.message;
    if (f.pattern === ACADEMIC_YEAR_PATTERN) {
      const m = raw.match(ACADEMIC_YEAR_PATTERN.regex);
      if (m && Number(m[2]) !== Number(m[1]) + 1) errors[f.name] = 'Les deux années doivent se suivre.';
    }
  }
  return errors;
}

/** Valeurs du formulaire -> corps JSON (chaîne vide -> null, nombres avec point décimal). */
export function toPayload(fields: FieldDef[], values: FormValues): Record<string, unknown> {
  const body: Record<string, unknown> = {};
  for (const f of fields) {
    const raw = (values[f.name] ?? '').trim();
    body[f.name] = raw === '' ? null : f.type === 'number' ? raw.replace(',', '.') : raw;
  }
  return body;
}

/** Objet API -> valeurs de formulaire. */
export function toValues(fields: FieldDef[], source?: object | null): FormValues {
  const values: FormValues = {};
  const record = (source || {}) as Record<string, unknown>;
  for (const f of fields) {
    const v = record[f.name];
    values[f.name] = v === null || v === undefined ? '' : String(v);
  }
  return values;
}

export function decimal(value: string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  return new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 3 }).format(Number(value));
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return '';
  const [y, m, d] = value.split('-');
  return `${d}/${m}/${y}`;
}
