import { useEffect, useRef, useState, useSyncExternalStore } from 'react'

/** Phones get the app-style layout. phone.css uses the same condition. */
const phone = window.matchMedia('(max-width: 640px), (max-height: 500px) and (pointer: coarse)')

function subscribe(onChange: () => void) {
  phone.addEventListener('change', onChange)
  return () => phone.removeEventListener('change', onChange)
}

export function usePhone(): boolean {
  return useSyncExternalStore(subscribe, () => phone.matches)
}

/** True while the on-screen keyboard is up: the page is much shorter than it has been at this width. */
export function useKeyboardOpen(): boolean {
  const [open, setOpen] = useState(false)
  const tallest = useRef<Record<number, number>>({})

  useEffect(() => {
    const view = window.visualViewport
    if (!view) return
    const check = () => {
      const width = window.innerWidth
      tallest.current[width] = Math.max(tallest.current[width] ?? 0, view.height)
      setOpen(tallest.current[width] - view.height > 150)
    }
    check()
    view.addEventListener('resize', check)
    return () => view.removeEventListener('resize', check)
  }, [])

  return open
}
