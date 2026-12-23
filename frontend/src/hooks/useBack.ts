import { useEffect, useRef } from 'react'

// Lets the phone's Back button close what is open (a sheet, a screen) before it
// leaves the app. Each open layer has one browser history entry, numbered from 1.
interface Layer {
  close: () => void
}

const layers: Layer[] = []
let moving = false
let timer: ReturnType<typeof setTimeout> | undefined

function depth(): number {
  return (window.history.state as { layer?: number } | null)?.layer ?? 0
}

/** Make the history match what is open. Runs late, so closing one layer and opening another cancel out. */
function settle() {
  if (moving) return
  const extra = depth() - layers.length
  if (extra > 0) {
    moving = true
    window.history.go(-extra)
    return
  }
  for (let next = depth() + 1; next <= layers.length; next++) window.history.pushState({ layer: next }, '')
}

function settleSoon() {
  clearTimeout(timer)
  timer = setTimeout(settle)
}

window.addEventListener('popstate', () => {
  if (moving) moving = false
  else for (const layer of layers.splice(depth()).reverse()) layer.close()
  settleSoon()
})

export function useBack(open: boolean, onBack: () => void) {
  const latest = useRef(onBack)
  useEffect(() => {
    latest.current = onBack
  })
  useEffect(() => {
    if (!open) return
    const layer: Layer = { close: () => latest.current() }
    layers.push(layer)
    settleSoon()
    return () => {
      const at = layers.indexOf(layer)
      if (at >= 0) layers.splice(at, 1)
      settleSoon()
    }
  }, [open])
}
