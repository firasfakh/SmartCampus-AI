// SmartCampus AI — Composants communs de la gestion du catalogue.
import React, { useState } from 'react';
import { Plus } from 'lucide-react';
import { errorMessage } from '../../services/api';
import { Button, Field, FormError, Modal, inputClass } from '../../components/ui';
import { FieldDef, FormValues, validate } from './catalogForm';

interface EntityFormModalProps {
  open: boolean;
  title: string;
  description?: string;
  fields: FieldDef[];
  initial: FormValues;
  submitLabel?: string;
  onSubmit: (values: FormValues) => Promise<void>;
  onClose: () => void;
}

/** Le formulaire n'est monté que lorsque la modale est ouverte : chaque ouverture repart des valeurs initiales. */
export const EntityFormModal: React.FC<EntityFormModalProps> = props => (props.open ? <EntityForm {...props} /> : null);

const EntityForm: React.FC<EntityFormModalProps> = ({
  title, description, fields, initial, submitLabel = 'Enregistrer', onSubmit, onClose,
}) => {
  const [values, setValues] = useState<FormValues>(initial);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const submit = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const found = validate(fields, values);
    setErrors(found);
    if (Object.keys(found).length) return;
    setSaving(true);
    setServerError(null);
    try {
      await onSubmit(values);
    } catch (e) {
      setServerError(errorMessage(e, "L'enregistrement a échoué."));
    } finally {
      setSaving(false);
    }
  };

  const formId = `form-${title.replace(/\W+/g, '-')}`;
  return (
    <Modal
      open
      title={title}
      description={description}
      onClose={onClose}
      size={fields.length > 5 ? 'lg' : 'md'}
      footer={(
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>Annuler</Button>
          <Button type="submit" form={formId} loading={saving}>{submitLabel}</Button>
        </>
      )}
    >
      <form id={formId} onSubmit={submit} noValidate className="space-y-4">
        <FormError message={serverError} />
        <div className={fields.length > 5 ? 'grid gap-4 sm:grid-cols-2' : 'space-y-4'}>
          {fields.map(f => {
            const id = `${formId}-${f.name}`;
            const common = {
              id,
              value: values[f.name] ?? '',
              placeholder: f.placeholder,
              'aria-invalid': !!errors[f.name],
              className: inputClass + (errors[f.name] ? ' border-red-300' : ''),
              onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
                setValues(v => ({ ...v, [f.name]: e.target.value })),
            };
            return (
              <Field key={f.name} label={f.label} htmlFor={id} required={f.required} hint={f.hint}
                error={errors[f.name]} className={f.wide || f.type === 'textarea' ? 'sm:col-span-2' : undefined}>
                {f.type === 'textarea' ? (
                  <textarea rows={3} {...common} />
                ) : f.type === 'select' ? (
                  <select {...common}>
                    {!f.required && <option value="">—</option>}
                    {f.options?.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </select>
                ) : (
                  <input
                    type={f.type === 'date' ? 'date' : 'text'}
                    inputMode={f.type === 'number' ? 'decimal' : undefined}
                    {...common}
                  />
                )}
              </Field>
            );
          })}
        </div>
      </form>
    </Modal>
  );
};

// ------------------------------------------------------------------ divers

export const SectionTitle: React.FC<{ title: string; count?: number; onAdd?: () => void; addLabel?: string; addDisabledReason?: string }> = ({
  title, count, onAdd, addLabel = 'Ajouter', addDisabledReason,
}) => (
  <div className="flex items-center justify-between gap-2">
    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
      {title}{count !== undefined && <span className="ml-1 text-slate-400">({count})</span>}
    </h3>
    {onAdd && (
      <Button size="sm" variant="secondary" icon={Plus} onClick={onAdd} disabled={!!addDisabledReason}
        title={addDisabledReason}>{addLabel}</Button>
    )}
  </div>
);

