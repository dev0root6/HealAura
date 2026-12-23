import { useEffect, useRef } from 'react'
import type { ReactNode, TouchEvent } from 'react'
import { useBack } from '../hooks/useBack'

interface SheetProps {
  title: string
  onClose: () => void
  children: ReactNode
}

/** A panel that slides up from the bottom. Closes with Back, a tap outside, or a swipe down on its top. */
export default function Sheet({ title, onClose, children }: SheetProps) {
  const box = useRef<HTMLDialogElement>(null)
  const from = useRef(0)
  useBack(true, onClose)

  useEffect(() => {
    const el = box.current
    if (el && !el.open) el.showModal()
    return () => el?.close()
  }, [])

  const pulled = (e: TouchEvent) => Math.max(0, e.changedTouches[0].clientY - from.current)

  function release(e: TouchEvent) {
    if (pulled(e) > 80) onClose()
    else if (box.current) box.current.style.translate = ''
  }

  return (
    <dialog
      ref={box}
      className="sheet"
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => e.target === box.current && onClose()}
    >
      <div className="sheet-body">
        <div
          className="sheet-head"
          onTouchStart={(e) => {
            from.current = e.touches[0].clientY
          }}
          onTouchMove={(e) => {
            if (box.current) box.current.style.translate = `0 ${pulled(e)}px`
          }}
          onTouchEnd={release}
          onTouchCancel={release}
        >
          <span className="sheet-grip" aria-hidden="true" />
          <h2>{title}</h2>
        </div>
        {children}
      </div>
    </dialog>
  )
}
