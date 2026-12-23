import { useEffect, useRef, useState } from 'react'
import type { LiveState } from '../hooks/useLiveVoice'
import { AURA_FRAGMENT, AURA_VERTEX } from './auraShader'

interface AuraProps {
  state: LiveState
  /** Loudness of the person's voice, 0 to 1. */
  level: number
}

// HealAura's coral (--o2). The hue shift carries it towards amber.
const COLOR = [1, 0.353, 0.373]
const COLOR_SHIFT = 0.3
// The shader costs 36 passes per pixel, so extra pixels on dense screens aren't worth it.
const MAX_PIXEL_RATIO = 1.5

/** How each state looks. `pulse` is brightness from, to, and seconds per beat. */
const LOOKS: Record<LiveState, { speed: number; scale: number; amplitude: number; frequency: number; pulse: number[] }> = {
  off: { speed: 10, scale: 0.2, amplitude: 1.2, frequency: 0.4, pulse: [1, 1, 1] },
  starting: { speed: 30, scale: 0.24, amplitude: 0.5, frequency: 1, pulse: [0.6, 1.4, 1] },
  listening: { speed: 20, scale: 0.27, amplitude: 1, frequency: 0.7, pulse: [1.2, 1.5, 1.6] },
  hearing: { speed: 26, scale: 0.27, amplitude: 1, frequency: 0.7, pulse: [1.5, 1.5, 1] },
  thinking: { speed: 30, scale: 0.28, amplitude: 0.5, frequency: 1, pulse: [0.5, 1.5, 0.8] },
  speaking: { speed: 70, scale: 0.3, amplitude: 0.75, frequency: 1.25, pulse: [1.5, 1.5, 1] },
}

function compile(gl: WebGLRenderingContext): WebGLProgram | null {
  const program = gl.createProgram()
  for (const [type, source] of [
    [gl.VERTEX_SHADER, AURA_VERTEX],
    [gl.FRAGMENT_SHADER, AURA_FRAGMENT],
  ] as const) {
    const shader = gl.createShader(type)
    if (!shader) return null
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    gl.attachShader(program, shader)
  }
  gl.linkProgram(program)
  return gl.getProgramParameter(program, gl.LINK_STATUS) ? program : null
}

/** The glowing ring in Live talk: it listens, thinks and speaks along with HealAura. */
export default function Aura({ state, level }: AuraProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const inputRef = useRef({ state, level })
  const [unsupported, setUnsupported] = useState(false)

  useEffect(() => {
    inputRef.current = { state, level }
  }, [state, level])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const gl = canvas.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false })
    const program = gl && compile(gl)
    if (!gl || !program) {
      setUnsupported(true)
      return
    }
    gl.useProgram(program)
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW)
    const position = gl.getAttribLocation(program, 'position')
    gl.enableVertexAttribArray(position)
    gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0)

    const locations = new Map<string, WebGLUniformLocation | null>()
    const set = (name: string, value: number) => {
      if (!locations.has(name)) locations.set(name, gl.getUniformLocation(program, name))
      gl.uniform1f(locations.get(name) ?? null, value)
    }
    set('uShape', 1)
    set('uSpeed', 1)
    set('uBlur', 0.2)
    set('uSpacing', 0.5)
    set('uVariance', 0.1)
    set('uSmoothing', 1)
    set('uColorShift', COLOR_SHIFT)
    gl.uniform3fv(gl.getUniformLocation(program, 'uColor'), COLOR)
    const resolution = gl.getUniformLocation(program, 'iResolution')

    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    const now = { ...LOOKS.starting, brightness: 1 }
    const started = performance.now()
    let last = started
    let flow = 0 // summed up, so a change of speed never makes the picture jump
    let frame = 0

    const draw = (time: number) => {
      frame = requestAnimationFrame(draw)
      const seconds = (time - started) / 1000
      const calm = reduced.matches
      const input = inputRef.current
      const look = LOOKS[input.state]
      const [from, to, beat] = look.pulse
      const wave = (1 - Math.cos((seconds / beat) * Math.PI)) / 2
      const brightness = calm ? (from + to) / 2 : from + (to - from) * wave

      let scale = look.scale
      if (input.state === 'hearing') scale += 0.1 * input.level * (calm ? 0.3 : 1)
      if (input.state === 'speaking' && !calm) scale += 0.02 * Math.sin(seconds * 7) * Math.sin(seconds * 2.3)

      // Ease towards the current look, at the same pace on any screen.
      const ease = 1 - Math.exp(-(time - last) / 140)
      flow += ((time - last) / 1000) * (calm ? look.speed * 0.05 : look.speed)
      last = time
      now.scale += (scale - now.scale) * ease
      now.amplitude += (look.amplitude - now.amplitude) * ease
      now.frequency += (look.frequency - now.frequency) * ease
      now.brightness += (brightness - now.brightness) * ease

      const ratio = Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO)
      const size = Math.max(1, Math.round(canvas.clientWidth * ratio))
      if (canvas.width !== size) {
        canvas.width = size
        canvas.height = size
        gl.viewport(0, 0, size, size)
      }
      gl.uniform2f(resolution, size, size)
      set('iTime', flow)
      set('uScale', now.scale)
      set('uAmplitude', now.amplitude)
      set('uFrequency', now.frequency)
      set('uMix', now.brightness)
      gl.drawArrays(gl.TRIANGLES, 0, 3)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [])

  if (unsupported) return <span className={`aura aura-plain ${state}`} aria-hidden="true" />
  return <canvas ref={canvasRef} className="aura" aria-hidden="true" />
}
