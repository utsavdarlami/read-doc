import { call, json } from './client'

export type Rect = [number, number, number, number]
export type Color = 'yellow' | 'green' | 'blue' | 'pink'
export const COLORS: Color[] = ['yellow', 'green', 'blue', 'pink']
/** Where an annotation sits on one page: rects as page fractions, and the block they fall in, if any. */
export type Anchor = { page: number; block_id: string | null; rects: Rect[] }
export type NewAnnotation = {
  kind: 'highlight' | 'underline'
  color: Color
  note: string
  quote: string
  anchors: Anchor[]
}
/** `page` and `top` say where it starts, for reading order. */
export type Annotation = NewAnnotation & { id: string; pdf_id: string; page: number; top: number; created: string }
export type AnnotationChange = Partial<Pick<Annotation, 'kind' | 'color' | 'note'>>

export const listAnnotations = (pdfId: string) => call<Annotation[]>(`/pdfs/${pdfId}/annotations`)
export const createAnnotation = (pdfId: string, a: NewAnnotation) =>
  call<Annotation>(`/pdfs/${pdfId}/annotations`, json('POST', a))
export const updateAnnotation = (id: string, fields: AnnotationChange) =>
  call<Annotation>(`/annotations/${id}`, json('PATCH', fields))
export const deleteAnnotation = (id: string) => call<void>(`/annotations/${id}`, { method: 'DELETE' })
