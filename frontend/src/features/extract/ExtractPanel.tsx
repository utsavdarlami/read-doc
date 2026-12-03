import { useEffect, useRef, useState } from 'react'
import { listSchemaExamples } from '../../lib/api'
import type { Extraction, ExtractSchema, FieldValue, NewValue, Pdf, Prop, SchemaExample } from '../../lib/api'
import { writeClipboard } from '../../lib/clipboard'
import { agoPhrase, plural } from '../../lib/format'
import { useList } from '../../hooks/useList'
import { CloseIcon, CopyIcon, FieldsIcon, PencilIcon, RetryIcon } from '../../components/icons'
import { ConfirmDialog } from '../../components/Dialogs'
import { Menu } from '../../components/Menu'
import { CHECK_BELOW, counts, kindOf, pageOf, plainValues, rowsOf, title, valueAt } from './fields'
import { SchemaDialog } from './SchemaDialog'
import type { ExtractState } from './useExtract'

type Props = {
  x: ExtractState
  doc: Pdf
  /** This month, for someone with a limit. */
  pagesLeft?: number
  /** The document is still being parsed: nothing can run yet. */
  segmenting: boolean
  /** It has tables parsed before tables kept their cells: re-parsing would help. */
  oldTables: boolean
  /** Show a value in the document (`path` names it: "total", "items.2.price"). */
  onOpen: (path: string, value: FieldValue) => void
  /** The value shown in the document, if any. */
  shown?: string
  onCopied: () => void
  onCopyFailed: (e: unknown) => void
  onClose: () => void
}

const NEW = '__new' // the picker's "New schema…" option
const LONG_PAGES = 10 // past this, the panel says long documents aren't handled well yet

type Edit = (path: string, value: NewValue | null) => Promise<void>

/**
 * Extract: run a schema on the open document and see each value, with where it came from. Click a value to show it
 * in the document; values the model was less sure of say Check. Any value can be corrected: typed, or picked in the
 * page (the selection bar's "Use as"). See docs/extract-ui.md.
 */
export function ExtractPanel({
  x,
  doc,
  pagesLeft,
  segmenting,
  oldTables,
  onOpen,
  shown,
  onCopied,
  onCopyFailed,
  onClose,
}: Props) {
  const [dialog, setDialog] = useState<
    { kind: 'edit'; schema?: ExtractSchema; example?: SchemaExample } | { kind: 'delete'; schema: ExtractSchema }
  >()
  const list = useList(listSchemaExamples)
  const examples = Array.isArray(list.items) ? list.items : [] // without them, a schema starts blank
  const { schema, extraction } = x
  const queued = extraction?.status === 'queued'
  const canRun = !segmenting && !doc.error
  // What a run takes of this month's pages, for someone with a limit. Trying again after a failure is free.
  const cost = pagesLeft === undefined || queued || extraction?.status === 'failed' ? undefined : doc.pages

  async function save(name: string, json: ExtractSchema['json'], run: boolean, id?: string) {
    const s = await x.saveSchema(id, name, json)
    if (s && run) await x.run(s.id)
  }

  return (
    <aside className="notes extract" aria-label="Extract">
      <header className="notesHead">
        <div className="notesTitle">
          {x.schemas.length > 0 ? (
            <div className="select sm">
              <select
                value={schema?.id}
                onChange={e => (e.target.value === NEW ? setDialog({ kind: 'edit' }) : x.pick(e.target.value))}
                aria-label="Schema"
              >
                {x.schemas.map(s => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
                <option value={NEW}>New schema…</option>
              </select>
            </div>
          ) : (
            <span className="notesHeading">Extract</span>
          )}
          <div className="notesNav">
            {schema && (
              <Menu
                label={`Actions for schema ${schema.name}`}
                items={[
                  { label: 'Edit schema', onSelect: () => setDialog({ kind: 'edit', schema }) },
                  { label: 'New schema', onSelect: () => setDialog({ kind: 'edit' }) },
                  { label: 'Delete schema', danger: true, onSelect: () => setDialog({ kind: 'delete', schema }) },
                ]}
              />
            )}
            <button className="iconBtn sm" onClick={onClose} aria-label="Hide Extract" title="Hide Extract">
              <CloseIcon />
            </button>
          </div>
        </div>
        {schema && <Summary extraction={extraction} schema={schema} />}
      </header>

      <div className="notesBody extractBody" aria-live="polite" aria-busy={queued || undefined}>
        {x.schemasState === 'failed' ? (
          <LoadError what="the schemas" onRetry={x.reloadSchemas} />
        ) : x.schemasState === 'loading' ? (
          <FieldsSkeleton />
        ) : !schema ? (
          <Empty examples={examples} onNew={example => setDialog({ kind: 'edit', example })} />
        ) : (
          <>
            <Notes
              doc={doc}
              segmenting={segmenting}
              oldTables={oldTables}
              extraction={extraction}
              schema={schema}
              failedToLoad={x.extractionsState === 'failed'}
              onReload={x.reloadExtractions}
            />
            {x.extractionsState === 'loading' || (queued && !extraction?.result) ? (
              <FieldsSkeleton schema={schema} />
            ) : (
              <Fields schema={schema} extraction={extraction} onOpen={onOpen} shown={shown} onEdit={x.edit} />
            )}
          </>
        )}
      </div>

      {schema && (
        <footer className="extractFoot">
          {cost !== undefined && <span className="extractCost">Uses {plural(cost, 'page')}</span>}
          {extraction?.result && (
            <button
              className="pill"
              onClick={() =>
                writeClipboard(JSON.stringify(plainValues(extraction, schema.json), null, 2)).then(
                  onCopied,
                  onCopyFailed,
                )
              }
            >
              <CopyIcon />
              Copy JSON
            </button>
          )}
          <button className="pill primary" onClick={() => x.run()} disabled={!canRun || queued || x.starting}>
            {queued || x.starting ? 'Extracting…' : extraction ? 'Re-run' : 'Extract'}
          </button>
        </footer>
      )}

      {dialog?.kind === 'edit' && (
        <SchemaDialog
          schema={dialog.schema}
          examples={examples}
          example={dialog.example}
          canRun={canRun}
          onSave={(name, json, run) => save(name, json, run, dialog.schema?.id)}
          onClose={() => setDialog(undefined)}
        />
      )}
      {dialog?.kind === 'delete' && (
        <ConfirmDialog
          title={`Delete “${dialog.schema.name}”?`}
          confirmLabel="Delete schema"
          busyLabel="Deleting…"
          failure="Couldn't delete the schema. Check your connection, then try again."
          onConfirm={() => x.deleteSchema(dialog.schema.id)}
          onClose={() => setDialog(undefined)}
        >
          <p>
            This deletes the schema and the values extracted with it from every document, edits included. The documents
            stay. This can't be undone.
          </p>
        </ConfirmDialog>
      )}
    </aside>
  )
}

/** One line under the picker: where the run is, or what it found. */
function Summary({ extraction: e, schema }: { extraction?: Extraction; schema: ExtractSchema }) {
  let text: string
  if (!e) text = 'Not run on this document yet'
  else if (e.status === 'queued')
    text = e.running
      ? 'Extracting…'
      : e.ahead
        ? `Waiting behind ${e.ahead} ${e.ahead === 1 ? 'job' : 'jobs'}`
        : 'Starting…'
  else if (e.status === 'failed' && !e.result) text = 'The last run failed'
  else {
    const { found, check } = counts(e, schema.json)
    text = [
      e.finished ? `Ran ${agoPhrase(e.finished)}` : 'Ran',
      `${found} ${found === 1 ? 'value' : 'values'}`,
      check ? `${check} to check` : '',
    ]
      .filter(Boolean)
      .join(' · ')
  }
  return <p className="extractMeta">{text}</p>
}

/** What the user should know before trusting the values. */
function Notes({
  doc,
  segmenting,
  oldTables,
  extraction: e,
  schema,
  failedToLoad,
  onReload,
}: {
  doc: Pdf
  segmenting: boolean
  oldTables: boolean
  extraction?: Extraction
  schema: ExtractSchema
  failedToLoad: boolean
  onReload: () => void
}) {
  return (
    <>
      {failedToLoad && <LoadError what="this document's values" onRetry={onReload} />}
      {e?.status === 'failed' && (
        <p className="extractNote error" role="alert">
          The last run failed: {e.error}. {e.result ? 'The values below are from the run before. ' : ''}Run it again to
          retry.
        </p>
      )}
      {segmenting && <p className="extractNote">Extraction can start once parsing finishes.</p>}
      {doc.error && <p className="extractNote">The document failed to parse, so nothing can be extracted from it.</p>}
      {e?.result && e.status !== 'queued' && e.schema_hash !== schema.hash && (
        <p className="extractNote">The schema changed since this ran. Re-run to fill the new fields.</p>
      )}
      {oldTables && (
        <p className="extractNote">
          This document's tables were parsed before tables kept their cells, so values in them may be missed. Re-parse
          it from its ⋯ menu in the sidebar, then run this again.
        </p>
      )}
      {doc.pages > LONG_PAGES && (
        <p className="extractNote">
          Long documents aren't handled well yet: the model reads every page, so a value from the references or an
          appendix can win.
        </p>
      )}
    </>
  )
}

function Fields({
  schema,
  extraction,
  onOpen,
  shown,
  onEdit,
}: {
  schema: ExtractSchema
  extraction?: Extraction
  onOpen: (path: string, value: FieldValue) => void
  shown?: string
  onEdit: Edit
}) {
  return (
    <dl className="xFields">
      {Object.entries(schema.json.properties).map(([key, p]) => (
        <div key={key} className="xField">
          <dt>
            {title(key)}
            {kindOf(p) !== 'text' && kindOf(p) !== 'number' && kindOf(p) !== 'date' && extraction?.result && (
              <span className="xCount"> · {rowsOf(extraction, key)}</span>
            )}
          </dt>
          <dd>
            <FieldBody fieldKey={key} prop={p} extraction={extraction} onOpen={onOpen} shown={shown} onEdit={onEdit} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

function FieldBody({
  fieldKey: key,
  prop,
  extraction: e,
  onOpen,
  shown,
  onEdit,
}: {
  fieldKey: string
  prop: Prop
  extraction?: Extraction
  onOpen: (path: string, value: FieldValue) => void
  shown?: string
  onEdit: Edit
}) {
  const kind = kindOf(prop)
  if (!e?.result) return <span className="xNone">—</span>
  if (kind === 'list') {
    const n = rowsOf(e, key)
    if (!n) return <span className="xNone">None found</span>
    return (
      <ul className="xList">
        {Array.from({ length: n }, (_, i) => (
          <li key={i}>
            <Value
              path={`${key}.${i}`}
              name={`${title(key)} ${i + 1}`}
              extraction={e}
              onOpen={onOpen}
              shown={shown}
              onEdit={onEdit}
            />
          </li>
        ))}
      </ul>
    )
  }
  if (kind === 'table') {
    const cols = Object.keys(prop.items?.properties ?? {})
    const n = rowsOf(e, key)
    if (!n) return <span className="xNone">No rows found</span>
    return (
      <div className="xTableWrap">
        <table className="xTable">
          <thead>
            <tr>
              {cols.map(c => (
                <th key={c} scope="col">
                  {title(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Array.from({ length: n }, (_, i) => (
              <tr key={i}>
                {cols.map(c => (
                  <td key={c}>
                    <Value
                      compact
                      path={`${key}.${i}.${c}`}
                      name={`${title(c)}, row ${i + 1}`}
                      extraction={e}
                      onOpen={onOpen}
                      shown={shown}
                      onEdit={onEdit}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }
  return <Value path={key} name={title(key)} extraction={e} onOpen={onOpen} shown={shown} onEdit={onEdit} />
}

/**
 * One value: click (or Enter) shows it in the document; E or the pencil edits it. Shows Check when the model was
 * less sure (the score on hover and to screen readers), Edited when the user set it.
 */
function Value({
  path,
  name,
  extraction,
  compact,
  onOpen,
  shown,
  onEdit,
}: {
  path: string
  name: string
  extraction: Extraction
  compact?: boolean
  onOpen: (path: string, value: FieldValue) => void
  shown?: string
  onEdit: Edit
}) {
  const [editing, setEditing] = useState(false)
  const { value, edited } = valueAt(extraction, path)
  const check = !!value && !edited && (value.confidence ?? 1) < CHECK_BELOW
  const page = value && pageOf(value)
  const blocks = value ? [...new Set(value.source.map(s => s.block))] : []

  if (editing)
    return (
      <ValueEditor
        name={name}
        value={value}
        edited={edited}
        onSave={v => onEdit(path, v)}
        onClose={() => setEditing(false)}
      />
    )
  return (
    <div className={'xValue' + (compact ? ' compact' : '')}>
      <button
        className={'xValueText' + (value ? '' : ' missing') + (shown === path ? ' shown' : '')}
        aria-pressed={blocks.length ? shown === path : undefined}
        onClick={() => value && blocks.length && onOpen(path, value)}
        onKeyDown={e => {
          if (e.key === 'e' || e.key === 'E') {
            e.preventDefault()
            setEditing(true)
          }
        }}
        aria-label={`${name}: ${value ? value.text : 'not found'}${check ? `, check (confidence ${pct(value)})` : ''}${edited ? ', edited' : ''}. ${blocks.length ? 'Show in the document. ' : ''}E to edit.`}
        title={blocks.length ? `Show in the document${page ? ` (page ${page})` : ''}` : undefined}
      >
        {value ? value.text : 'Not found'}
      </button>
      {check && (
        <span className="tag warn" title={`The model's confidence: ${pct(value)}`}>
          Check
        </span>
      )}
      {edited && <span className="tag">Edited</span>}
      {!compact && page !== undefined && <span className="xPage">p.{page}</span>}
      <button
        className="iconBtn sm ghost xEdit"
        onClick={() => setEditing(true)}
        aria-label={`Edit ${name}`}
        title="Edit  E"
      >
        <PencilIcon />
      </button>
    </div>
  )
}

const pct = (v?: FieldValue) => `${Math.round((v?.confidence ?? 0) * 100)}%`

/** Type a value: Enter saves, Esc cancels. An edited value can go back to the model's. */
function ValueEditor({
  name,
  value,
  edited,
  onSave,
  onClose,
}: {
  name: string
  value?: FieldValue
  edited: boolean
  onSave: (v: NewValue | null) => Promise<void>
  onClose: () => void
}) {
  const [text, setText] = useState(value?.text ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string>()
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => input.current?.select(), [])

  async function save(v: NewValue | null) {
    setBusy(true)
    setError(undefined)
    try {
      await onSave(v)
      onClose()
    } catch {
      setError("Couldn't save. Check your connection, then try again.")
      setBusy(false)
    }
  }

  return (
    <form
      className="xEditor"
      onSubmit={e => {
        e.preventDefault()
        if (text.trim()) save({ text: text.trim(), source: value?.source ?? [] })
      }}
    >
      <input
        ref={input}
        value={text}
        onChange={e => setText(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Escape') {
            e.stopPropagation()
            onClose()
          }
        }}
        aria-label={`New value for ${name}`}
        maxLength={2000}
        disabled={busy}
      />
      <div className="xEditorActions">
        {edited && (
          <button type="button" className="linkBtn" onClick={() => save(null)} disabled={busy}>
            Use the model's value
          </button>
        )}
        <button type="button" className="pill sm" onClick={onClose} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="pill sm primary" disabled={busy || !text.trim()}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </div>
      {error && (
        <p className="formError" role="alert">
          {error}
        </p>
      )}
    </form>
  )
}

function Empty({ examples, onNew }: { examples: SchemaExample[]; onNew: (example?: SchemaExample) => void }) {
  return (
    <div className="notesEmpty">
      <span className="emptyIcon">
        <FieldsIcon />
      </span>
      <strong>Pull values out of documents</strong>
      <p>
        A schema lists the values to pull out of documents like this one: totals, dates, line items. Every value links
        to where it was found.
      </p>
      <button className="pill primary emptyAction" onClick={() => onNew()}>
        New schema
      </button>
      {examples.length > 0 && (
        <>
          <p className="examplesLead">Or start from an example:</p>
          <div className="examples">
            {examples.map(e => (
              <button key={e.name} className="pill sm" onClick={() => onNew(e)}>
                {e.name}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

function LoadError({ what, onRetry }: { what: string; onRetry: () => void }) {
  return (
    <div className="askError" role="alert">
      <span>Couldn't load {what}.</span>
      <button className="pill" onClick={onRetry}>
        <RetryIcon />
        Try again
      </button>
    </div>
  )
}

/** Placeholders in the fields' shape while values load or a first run is under way. */
function FieldsSkeleton({ schema }: { schema?: ExtractSchema }) {
  const keys = schema ? Object.keys(schema.json.properties) : ['a', 'b', 'c']
  return (
    <dl className="xFields" aria-hidden="true">
      {keys.map(k => (
        <div key={k} className="xField skeleton">
          <dt>{schema ? title(k) : <span />}</dt>
          <dd>
            <span />
          </dd>
        </div>
      ))}
    </dl>
  )
}
