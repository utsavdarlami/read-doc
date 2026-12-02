// A schema's fields as the editor shows them, and back to the JSON Schema the backend stores; plus the helpers the
// panel uses to read values out of an extraction (edits first) and cite where they came from.
import type { Extraction, FieldValue, Item, JsonSchema, Prop } from '../../lib/api'

export type Kind = 'text' | 'number' | 'date' | 'list' | 'table'

export const KINDS: { kind: Kind; label: string }[] = [
  { kind: 'text', label: 'Text' },
  { kind: 'number', label: 'Number' },
  { kind: 'date', label: 'Date' },
  { kind: 'list', label: 'List of text' },
  { kind: 'table', label: 'Table' },
]

/**
 * One field in the editor. `name` is what the user types ("customer name"); `key` the property it came from, kept
 * while the name still reads the same, so existing values and edits stay attached to it.
 */
export type Field = {
  id: string
  key?: string
  name: string
  kind: Kind
  description: string
  required: boolean // a table column only: rows without it are dropped
  columns: Field[] // a table only
}

/** A value below this confidence gets a Check tag. Right values had a median of 0.99, wrong ones 0.91. */
export const CHECK_BELOW = 0.95

let ids = 0
const newId = () => `f${++ids}`

export const blankField = (kind: Kind = 'text'): Field => ({
  id: newId(),
  name: '',
  kind,
  description: '',
  required: true,
  columns: kind === 'table' ? [blankField()] : [],
})

/** customerName / customer_name → "customer name", as the extractor reads it. */
export const label = (key: string) =>
  key
    .replace(/(?<=[a-z0-9])(?=[A-Z])/g, ' ')
    .replace(/_/g, ' ')
    .toLowerCase()

/** "customer name" → "customerName". */
export const keyOf = (name: string) =>
  name
    .trim()
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)
    .map((w, i) => (i ? w[0].toUpperCase() + w.slice(1) : w))
    .join('')

/** A field's label as shown: "Customer name". */
export const title = (key: string) => label(key).replace(/^./, c => c.toUpperCase())

export function kindOf(p: Prop): Kind {
  if (p.type === 'array') return p.items?.type === 'object' ? 'table' : 'list'
  if (p.type === 'number' || p.type === 'integer') return 'number'
  return p.format === 'date' ? 'date' : 'text'
}

function toField(key: string, p: Prop, required: string[] = []): Field {
  const kind = kindOf(p)
  return {
    id: newId(),
    key,
    name: label(key),
    kind,
    description: p.description ?? '',
    required: required.includes(key),
    columns:
      kind === 'table'
        ? Object.entries(p.items?.properties ?? {}).map(([k, c]) => toField(k, c, p.items?.required ?? []))
        : [],
  }
}

export const fromSchema = (schema: JsonSchema): Field[] =>
  Object.entries(schema.properties).map(([k, p]) => toField(k, p))

const fieldKey = (f: Field) => (f.key && label(f.key) === f.name.trim().toLowerCase() ? f.key : keyOf(f.name))

function toProp(f: Field): Prop {
  const description = f.description.trim() ? { description: f.description.trim() } : {}
  switch (f.kind) {
    case 'number':
      return { type: 'number', ...description }
    case 'date':
      return { type: 'string', format: 'date', ...description }
    case 'list':
      return { type: 'array', items: { type: 'string' }, ...description }
    case 'table':
      return {
        type: 'array',
        ...description,
        items: {
          type: 'object',
          properties: Object.fromEntries(f.columns.map(c => [fieldKey(c), toProp(c)])),
          required: f.columns.filter(c => c.required).map(fieldKey),
        },
      }
    default:
      return { type: 'string', ...description }
  }
}

export const toSchema = (fields: Field[]): JsonSchema => ({
  type: 'object',
  properties: Object.fromEntries(fields.map(f => [fieldKey(f), toProp(f)])),
})

/** What's wrong with the fields, for the editor to say before saving; undefined when they can be saved. */
export function problem(fields: Field[]): string | undefined {
  if (!fields.length) return 'Add at least one field.'
  const check = (list: Field[], where: string): string | undefined => {
    const keys = list.map(fieldKey)
    if (keys.some(k => !k)) return `Every field ${where}needs a name.`
    const twice = keys.find((k, i) => keys.indexOf(k) !== i)
    if (twice) return `Two fields ${where}are both called “${label(twice)}”.`
  }
  const top = check(fields, '')
  if (top) return top
  for (const f of fields.filter(f => f.kind === 'table')) {
    const name = f.name.trim() || 'a table'
    if (!f.columns.length) return `Table “${name}” needs at least one column.`
    const inner = check(f.columns, `in “${name}” `)
    if (inner) return inner
  }
}

// Reading values.

/** The value at `path`: the user's edit if there is one, else the model's. */
export function valueAt(x: Extraction | undefined, path: string): { value?: FieldValue; edited: boolean } {
  if (!x) return { edited: false }
  if (x.edits[path]) return { value: x.edits[path], edited: true }
  const [key, i, col] = path.split('.')
  const top = x.result?.[key]
  if (i === undefined) return { value: (top as FieldValue | null) ?? undefined, edited: false }
  const entry = Array.isArray(top) ? top[Number(i)] : undefined
  const value = col === undefined ? (entry as FieldValue | undefined) : (entry as Item | undefined)?.[col]
  return { value, edited: false }
}

/** How many rows a list or table field has (from the model's result). */
export const rowsOf = (x: Extraction | undefined, key: string) => {
  const v = x?.result?.[key]
  return Array.isArray(v) ? v.length : 0
}

/** The values with edits applied, as plain JSON: what Copy JSON gives. */
export function plainValues(x: Extraction, schema: JsonSchema) {
  const text = (path: string) => valueAt(x, path).value?.text ?? null
  return Object.fromEntries(
    Object.entries(schema.properties).map(([key, p]) => {
      const kind = kindOf(p)
      if (kind === 'list') return [key, Array.from({ length: rowsOf(x, key) }, (_, i) => text(`${key}.${i}`))]
      if (kind === 'table') {
        const cols = Object.keys(p.items?.properties ?? {})
        const rows = Array.from({ length: rowsOf(x, key) }, (_, i) =>
          Object.fromEntries(cols.map(c => [c, text(`${key}.${i}.${c}`)])),
        )
        return [key, rows]
      }
      return [key, text(key)]
    }),
  )
}

/** Counts for the panel's summary: values found, and how many of the model's are below CHECK_BELOW. */
export function counts(x: Extraction, schema: JsonSchema) {
  let found = 0,
    check = 0
  const see = (path: string) => {
    const { value, edited } = valueAt(x, path)
    if (!value) return
    found++
    if (!edited && (value.confidence ?? 1) < CHECK_BELOW) check++
  }
  for (const [key, p] of Object.entries(schema.properties)) {
    const kind = kindOf(p)
    if (kind === 'list') for (let i = 0; i < rowsOf(x, key); i++) see(`${key}.${i}`)
    else if (kind === 'table')
      for (let i = 0; i < rowsOf(x, key); i++)
        for (const c of Object.keys(p.items?.properties ?? {})) see(`${key}.${i}.${c}`)
    else see(key)
  }
  return { found, check }
}

/** The page a value starts on, from its first source block ("pdf:page:index"). */
export const pageOf = (v: FieldValue) => (v.source[0] ? Number(v.source[0].block.split(':')[1]) : undefined)
