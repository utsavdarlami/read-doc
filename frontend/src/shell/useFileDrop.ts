import { useEffect, useRef, useState } from 'react'
import { draggingFiles, droppedFiles } from '../lib/files'

/**
 * Files dropped anywhere on the app. `dragging` is true while files are over the window; spread `handlers` on the
 * app's root. `accept` is false when there's nowhere to put them (no project open): the drop is refused.
 */
export function useFileDrop(onFiles: (files: File[]) => void, accept: boolean) {
  const [dragging, setDragging] = useState(false)
  const depth = useRef(0) // dragenter/dragleave fire for every child crossed; count to know when we really left

  // A file dropped where React's handlers don't reach (or missed by them) must never replace the app with the file.
  useEffect(() => {
    const guard = (e: DragEvent) => {
      if (e.dataTransfer && draggingFiles(e.dataTransfer)) e.preventDefault()
    }
    addEventListener('dragover', guard)
    addEventListener('drop', guard)
    return () => {
      removeEventListener('dragover', guard)
      removeEventListener('drop', guard)
    }
  }, [])

  const hasFiles = (e: React.DragEvent) => draggingFiles(e.dataTransfer)
  const handlers = {
    onDragEnter: (e: React.DragEvent) => {
      if (hasFiles(e)) {
        depth.current++
        setDragging(true)
      }
    },
    onDragLeave: (e: React.DragEvent) => {
      if (hasFiles(e) && --depth.current <= 0) {
        depth.current = 0
        setDragging(false)
      }
    },
    // dropEffect is left to the browser when accepting: forcing 'copy' refuses drags that only offer 'move', which
    // some file managers do, and then no drop event fires at all.
    onDragOver: (e: React.DragEvent) => {
      if (hasFiles(e)) {
        e.preventDefault()
        if (!accept) e.dataTransfer.dropEffect = 'none'
      }
    },
    onDrop: (e: React.DragEvent) => {
      e.preventDefault()
      depth.current = 0
      setDragging(false)
      onFiles(droppedFiles(e.dataTransfer))
    },
  }
  return { dragging, handlers }
}
