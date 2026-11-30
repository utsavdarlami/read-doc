import { useEffect, useState, type RefObject } from 'react'

/**
 * The page being read: the one under a line a quarter of the way down the view (the same line the outline uses), or
 * 1 before any page is drawn. `doc` is the open document; the page is found again when it changes.
 */
export function useCurrentPage(readerRef: RefObject<HTMLElement | null>, doc: unknown) {
  const [page, setPage] = useState(1)

  useEffect(() => {
    const reader = readerRef.current
    if (!reader || !doc) return
    let frame = 0
    const update = () => {
      frame = 0
      const y = reader.scrollTop + reader.clientHeight / 4
      const pages = reader.querySelectorAll<HTMLElement>('.page[data-page]')
      // Pages are in order, so search for the last one starting above the line.
      let lo = 0,
        hi = pages.length - 1,
        found = 0
      while (lo <= hi) {
        const mid = (lo + hi) >> 1
        if (pages[mid].offsetTop <= y) {
          found = mid
          lo = mid + 1
        } else hi = mid - 1
      }
      const n = Number(pages[found]?.dataset.page)
      if (n) setPage(n)
    }
    const schedule = () => {
      frame ||= requestAnimationFrame(update)
    }
    update()
    reader.addEventListener('scroll', schedule)
    const ro = new ResizeObserver(schedule) // zoom changes page heights without always scrolling
    ro.observe(reader)
    if (reader.firstElementChild) ro.observe(reader.firstElementChild)
    return () => {
      reader.removeEventListener('scroll', schedule)
      ro.disconnect()
      cancelAnimationFrame(frame)
    }
  }, [readerRef, doc])

  return page
}
