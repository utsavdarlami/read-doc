import { call, json } from './client'
import type { Rect } from './annotations'

/** Where a value was read: a block, and in a table the cell [row, col], or else the block's line (docling's cell). */
export type Source = { block: string; cell: [number, number] | null; line?: number }
/** Where a value is on a page: its table cell, the part of its block's lines holding it, or the whole block. */
export type Place = { page: number; box: Rect }
/** One extracted value: text as printed in the document. `confidence` (0..1) is the model's; an edit has none.
 * `places` come from the server, worked out from its sources each time it's served. */
export type FieldValue = { text: string; confidence?: number; source: Source[]; places?: Place[] }
/** A value the user sets: typed (cited to the model's sources), or picked in the page with its selection's places. */
export type NewValue = { text: string; source: Source[]; places?: Place[] }

/** A field of a schema, in JSON Schema. Tables are arrays of objects; their columns are text or numbers. */
export type Prop = {
  type: 'string' | 'number' | 'integer' | 'array' | 'object'
  description?: string
  format?: string
  items?: Prop & { properties?: Record<string, Prop>; required?: string[] }
}
export type JsonSchema = { type: 'object'; properties: Record<string, Prop> }

/** What to extract from a project's documents. `hash` changes when the fields do. */
export type ExtractSchema = {
  id: string
  project_id: string
  name: string
  json: JsonSchema
  hash: string
  created: string
  updated: string
}

/** A table's item: column name → value. */
export type Item = Record<string, FieldValue | undefined>
/** The values, in the schema's shape: a field's value (or null), a list of values, or a table's items. */
export type Result = Record<string, FieldValue | null | FieldValue[] | Item[]>

/**
 * One document read with one schema: the latest run and the user's edits (path → value, e.g. "total" or
 * "items.2.price"), which survive re-runs. While `queued`, `running` and `ahead` say where the run is, when known.
 * `schema_hash` differs from the schema's own once its fields were changed after the run.
 */
export type Extraction = {
  id: string
  pdf_id: string
  schema_id: string
  run: number
  schema_hash: string
  status: 'queued' | 'done' | 'failed'
  result: Result | null
  error: string | null
  edits: Record<string, FieldValue>
  created: string
  finished: string | null
  running?: boolean
  ahead?: number
}

/** A schema to start from, for a usual kind of document. */
export type SchemaExample = { name: string; json: JsonSchema }

export const listSchemaExamples = () => call<SchemaExample[]>('/schema-examples')
export const listSchemas = (projectId: string, signal?: AbortSignal) =>
  call<ExtractSchema[]>(`/projects/${projectId}/schemas`, { signal })
export const createSchema = (projectId: string, name: string, schema: JsonSchema) =>
  call<ExtractSchema>(`/projects/${projectId}/schemas`, json('POST', { name, json: schema }))
export const updateSchema = (id: string, name: string, schema: JsonSchema) =>
  call<ExtractSchema>(`/schemas/${id}`, json('PUT', { name, json: schema }))
/** Deletes the schema and every extraction made with it. */
export const deleteSchema = (id: string) => call<void>(`/schemas/${id}`, { method: 'DELETE' })

/** The document's extractions, one per schema it was run with. */
export const listExtractions = (pdfId: string, signal?: AbortSignal) =>
  call<Extraction[]>(`/pdfs/${pdfId}/extractions`, { signal })
/** Runs the schema on the document (queued on the GPU worker); poll listExtractions until it's done. */
export const runExtraction = (pdfId: string, schemaId: string) =>
  call<Extraction>(`/pdfs/${pdfId}/extractions`, json('POST', { schema_id: schemaId }))
/** Sets the user's value for a field, or (null) goes back to the model's. */
export const editValue = (id: string, path: string, value: NewValue | null) =>
  call<Extraction>(`/extractions/${id}/edits`, json('PATCH', { path, value }))
