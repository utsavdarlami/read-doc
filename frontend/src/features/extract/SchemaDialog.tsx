import { useId, useState } from 'react'
import type { ExtractSchema, JsonSchema, SchemaExample } from '../../lib/api'
import { Modal } from '../../components/Dialogs'
import { useAction } from '../../hooks/useAction'
import { CloseIcon, PlusIcon } from '../../components/icons'
import { KINDS, blankField, fromSchema, problem, toSchema, type Field, type Kind } from './fields'

type Props = {
  /** The schema to edit; a new one when absent. */
  schema?: ExtractSchema
  /** What a new one can start from, and which of them it starts from now. */
  examples: SchemaExample[]
  example?: SchemaExample
  /** Whether "Save and run" is offered: the document is parsed. */
  canRun: boolean
  onSave: (name: string, json: JsonSchema, run: boolean) => Promise<void>
  onClose: () => void
}

const MAX_NAME = 120
const COLUMN_KINDS = KINDS.filter(k => k.kind !== 'list' && k.kind !== 'table')

/**
 * Write a schema: a name and its fields, each with a type and a description (the model reads it). "Edit as JSON"
 * shows the same schema as JSON Schema, for pasting one from elsewhere; invalid JSON stays in that view and says why.
 */
export function SchemaDialog({ schema, examples, example, canRun, onSave, onClose }: Props) {
  const start = schema ?? example
  const [from, setFrom] = useState(example?.name ?? '') // the example's name; '': a blank schema
  const [name, setName] = useState(start?.name ?? '')
  const [fields, setFields] = useState<Field[]>(() => (start ? fromSchema(start.json) : [blankField()]))
  const [view, setView] = useState<'fields' | 'json'>('fields')
  const [text, setText] = useState('')
  const [jsonError, setJsonError] = useState<string>()
  const [serverError, setServerError] = useState<string>()
  const { busy, run } = useAction(onClose)
  const nameId = useId()
  const fromId = useId()

  /** Starts over from an example, or from nothing. */
  function startFrom(exampleName: string) {
    const e = examples.find(x => x.name === exampleName)
    setFrom(exampleName)
    setName(e?.name ?? '')
    setFields(e ? fromSchema(e.json) : [blankField()])
    setView('fields')
    setJsonError(undefined)
    setServerError(undefined)
  }

  /** The schema as it stands, or why it can't be saved. */
  function current(): { json?: JsonSchema; error?: string } {
    if (view === 'json') {
      const parsed = parse(text)
      if (parsed.error) return parsed
      const p = problem(fromSchema(parsed.json!))
      return p ? { error: p } : parsed
    }
    const p = problem(fields)
    return p ? { error: p } : { json: toSchema(fields) }
  }

  function showJson() {
    setText(JSON.stringify(toSchema(fields), null, 2))
    setJsonError(undefined)
    setView('json')
  }

  function showFields() {
    const parsed = parse(text)
    if (parsed.error) return setJsonError(parsed.error)
    setFields(fromSchema(parsed.json!))
    setView('fields')
  }

  function save(andRun: boolean) {
    const { json, error } = current()
    if (error || !json) return view === 'json' ? setJsonError(error) : setServerError(error)
    if (!name.trim()) return setServerError('Give the schema a name.')
    setServerError(undefined)
    run(
      () =>
        onSave(name.trim(), json, andRun).catch(e => {
          setServerError(e instanceof Error ? e.message : String(e))
          throw e
        }),
      '',
    )
  }

  const update = (id: string, change: Partial<Field>) => setFields(fs => replaceField(fs, id, change))
  const remove = (id: string) => setFields(fs => removeField(fs, id))

  return (
    <Modal
      wide
      title={schema ? 'Edit schema' : 'New schema'}
      description="The values to pull out of documents like this one. The model reads each field's description, so say what the value is."
      onClose={onClose}
      busy={busy}
      onSubmit={() => save(canRun)}
      actions={
        <>
          <button type="button" className="pill" onClick={onClose} disabled={busy}>
            Cancel
          </button>
          {canRun && (
            <button type="button" className="pill" onClick={() => save(false)} disabled={busy}>
              Save
            </button>
          )}
          <button type="submit" className="pill primary" disabled={busy}>
            {busy ? 'Saving…' : canRun ? 'Save and run' : 'Save'}
          </button>
        </>
      }
    >
      <div className="schemaForm">
        {!schema && examples.length > 0 && (
          <div className="field">
            <label htmlFor={fromId}>Start from</label>
            <div className="select">
              <select id={fromId} value={from} onChange={e => startFrom(e.target.value)}>
                <option value="">A blank schema</option>
                {examples.map(e => (
                  <option key={e.name} value={e.name}>
                    {e.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}
        <div className="field">
          <label htmlFor={nameId}>Name</label>
          <input
            id={nameId}
            value={name}
            onChange={e => setName(e.target.value)}
            maxLength={MAX_NAME}
            placeholder="Receipt"
            autoComplete="off"
            data-autofocus
          />
        </div>

        <div className="schemaFieldsHead">
          <span className="schemaLabel">Fields</span>
          <button type="button" className="linkBtn" onClick={view === 'fields' ? showJson : showFields}>
            {view === 'fields' ? 'Edit as JSON' : 'Edit as fields'}
          </button>
        </div>

        {view === 'fields' ? (
          <div className="schemaFields">
            {fields.map(f => (
              <FieldRow key={f.id} field={f} onChange={update} onRemove={remove} />
            ))}
            <button type="button" className="pill sm addField" onClick={() => setFields(fs => [...fs, blankField()])}>
              <PlusIcon />
              Add field
            </button>
          </div>
        ) : (
          <div className="field">
            <textarea
              className="schemaJson"
              aria-label="Schema as JSON Schema"
              value={text}
              onChange={e => {
                setText(e.target.value)
                setJsonError(undefined)
              }}
              spellCheck={false}
              rows={14}
              aria-invalid={!!jsonError || undefined}
            />
            {jsonError && (
              <p className="formError" role="alert">
                {jsonError}
              </p>
            )}
          </div>
        )}

        {serverError && (
          <p className="formError" role="alert">
            {serverError}
          </p>
        )}
      </div>
    </Modal>
  )
}

/** One field: name, type, remove; its description below. A table lists its columns under it. */
function FieldRow({
  field: f,
  column,
  onChange,
  onRemove,
}: {
  field: Field
  column?: boolean
  onChange: (id: string, change: Partial<Field>) => void
  onRemove: (id: string) => void
}) {
  const kinds = column ? COLUMN_KINDS : KINDS
  const what = column ? 'column' : 'field'
  return (
    <div className={'schemaField' + (column ? ' column' : '')}>
      <div className="schemaFieldLine">
        <input
          className="input"
          value={f.name}
          onChange={e => onChange(f.id, { name: e.target.value })}
          placeholder={column ? 'Column name' : 'Field name, e.g. total paid'}
          aria-label={`${column ? 'Column' : 'Field'} name`}
          maxLength={80}
        />
        <div className="select kindSelect">
          <select
            value={f.kind}
            onChange={e => {
              const kind = e.target.value as Kind
              onChange(f.id, { kind, columns: kind === 'table' && !f.columns.length ? [blankField()] : f.columns })
            }}
            aria-label={`Type of ${f.name || `this ${what}`}`}
          >
            {kinds.map(k => (
              <option key={k.kind} value={k.kind}>
                {k.label}
              </option>
            ))}
          </select>
        </div>
        {column && (
          <label className="required" title="Rows without this column are left out (section rows, totals)">
            <input
              type="checkbox"
              checked={f.required}
              onChange={e => onChange(f.id, { required: e.target.checked })}
            />
            Required
          </label>
        )}
        <button
          type="button"
          className="iconBtn sm ghost"
          onClick={() => onRemove(f.id)}
          aria-label={`Remove ${f.name || `this ${what}`}`}
          title={`Remove ${what}`}
        >
          <CloseIcon />
        </button>
      </div>
      <input
        className="input description"
        value={f.description}
        onChange={e => onChange(f.id, { description: e.target.value })}
        placeholder="Description: what the value is, and what to leave out"
        aria-label={`Description of ${f.name || `this ${what}`}`}
        maxLength={1000}
      />
      {f.kind === 'table' && (
        <div className="schemaColumns">
          {f.columns.map(c => (
            <FieldRow key={c.id} field={c} column onChange={onChange} onRemove={onRemove} />
          ))}
          <button
            type="button"
            className="linkBtn"
            onClick={() => onChange(f.id, { columns: [...f.columns, blankField()] })}
          >
            + Add column
          </button>
        </div>
      )}
    </div>
  )
}

const replaceField = (fs: Field[], id: string, change: Partial<Field>): Field[] =>
  fs.map(f => (f.id === id ? { ...f, ...change } : { ...f, columns: replaceField(f.columns, id, change) }))

const removeField = (fs: Field[], id: string): Field[] =>
  fs.filter(f => f.id !== id).map(f => ({ ...f, columns: removeField(f.columns, id) }))

/** The JSON view's text as a schema, or what's wrong with it. */
function parse(text: string): { json?: JsonSchema; error?: string } {
  let value: unknown
  try {
    value = JSON.parse(text)
  } catch (e) {
    return { error: `That isn't valid JSON: ${e instanceof Error ? e.message : e}` }
  }
  const v = value as JsonSchema
  if (!v || typeof v !== 'object' || v.type !== 'object' || typeof v.properties !== 'object' || !v.properties)
    return { error: 'A schema is a JSON object with "type": "object" and its fields under "properties".' }
  const nested = Object.entries(v.properties).find(([, p]) => p?.type === 'object')
  if (nested) return { error: `“${nested[0]}” is a nested object, which isn't supported yet. Use a table instead.` }
  return { json: v }
}
