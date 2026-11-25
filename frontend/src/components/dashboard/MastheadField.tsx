import { useEffect, useRef } from 'react'

import { useReducedMotion } from '@/lib/motion'

interface MastheadFieldProps {
  /** The report's frequency: 1 / frequency of the audience dots light up as delivery reaches them.
      Null before a report exists (the upload screen). */
  frequency: number | null
}

const SPACING = 24 // px between dots
const DOT = 2 // px, square: cheaper than arcs and crisp at any pixel ratio
const BAND = 260 // px, half-width of the delivery wave
const PERIOD = 11000 // ms for one wave to cross the field
const POINTER_RADIUS = 140 // px
const INK = '#ffffff'
const ACCENT = '#1496e8' // brand blue

interface Dot {
  x: number
  y: number
  /** Reached by delivery (brand blue in the wave) or a repeat impression (white). */
  reached: boolean
  /** Quieter on the left, where the title sits; full on the empty right of the masthead. */
  weight: number
  phase: number
}

const smoothstep = (edge0: number, edge1: number, x: number) => {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)))
  return t * t * (3 - 2 * t)
}

/**
 * The masthead's background: a field of audience dots that a slow wave of delivery crosses,
 * lighting the reached share in brand blue. The pointer, or a file being dragged in, lifts the
 * dots around it. Opacity only, no libraries; paused off screen and in background tabs. Under
 * reduced motion it is drawn once, still.
 */
export function MastheadField({ frequency }: MastheadFieldProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const reduced = useReducedMotion()
  const share = frequency && frequency >= 1 ? 1 / frequency : 0.35

  useEffect(() => {
    const canvas = canvasRef.current
    const context = canvas?.getContext('2d')
    const host = canvas?.parentElement
    if (!canvas || !context || !host) return

    let width = 0
    let height = 0
    let frame = 0
    let visible = true
    let dots: Dot[] = []
    let pointer: { x: number; y: number } | null = null

    const resize = () => {
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      width = canvas.clientWidth
      height = canvas.clientHeight
      canvas.width = Math.round(width * ratio)
      canvas.height = Math.round(height * ratio)
      context.setTransform(ratio, 0, 0, ratio, 0, 0)
      dots = []
      for (let y = SPACING / 2; y < height; y += SPACING) {
        for (let x = SPACING / 2; x < width; x += SPACING) {
          dots.push({
            x,
            y,
            reached: Math.random() < share,
            weight: 0.3 + 0.7 * smoothstep(0.2, 0.7, x / width),
            phase: Math.random() * Math.PI * 2,
          })
        }
      }
      if (reduced) draw(0)
    }

    const paint = (color: string, alphaOf: (dot: Dot) => number) => {
      context.fillStyle = color
      for (const dot of dots) {
        const alpha = alphaOf(dot)
        if (alpha <= 0.01) continue
        context.globalAlpha = alpha
        context.fillRect(dot.x - DOT / 2, dot.y - DOT / 2, DOT, DOT)
      }
    }

    function draw(time: number) {
      context!.clearRect(0, 0, width, height)
      // The wave front travels left to right with a gentle bend, so it never reads as a rule.
      const front = ((time % PERIOD) / PERIOD) * (width + BAND * 2) - BAND
      const bendAt = (dot: Dot) => front + Math.sin(dot.y / 90 + time / 3000) * 48
      const lift = (dot: Dot) => {
        if (reduced) return 0
        const distance = Math.abs(dot.x - bendAt(dot)) / BAND
        const wave = distance < 1 ? (1 - distance) ** 2 : 0
        let near = 0
        if (pointer) {
          const d = Math.hypot(dot.x - pointer.x, dot.y - pointer.y) / POINTER_RADIUS
          near = d < 1 ? (1 - d) ** 2 * 0.6 : 0
        }
        return Math.min(1, wave + near)
      }
      const shimmer = (dot: Dot) => (reduced ? 1 : 0.75 + 0.25 * Math.sin(time / 1700 + dot.phase))
      // Reached dots stay faintly blue behind the wave, so reach visibly builds across the field.
      const trail = (dot: Dot) => {
        if (reduced) return 0.22
        const behind = bendAt(dot) - dot.x
        return behind > 0 ? 0.3 * Math.max(0, 1 - behind / (width * 0.9)) : 0
      }
      paint(INK, (dot) => dot.weight * (0.1 * shimmer(dot) + (dot.reached ? 0 : 0.3 * lift(dot))))
      paint(ACCENT, (dot) => (dot.reached ? dot.weight * Math.min(1, lift(dot) + trail(dot)) : 0))
      context!.globalAlpha = 1
      if (!reduced && visible && document.visibilityState === 'visible') frame = requestAnimationFrame(draw)
    }

    const start = () => {
      cancelAnimationFrame(frame)
      if (!reduced && visible && document.visibilityState === 'visible') frame = requestAnimationFrame(draw)
    }

    const onPointer = (event: MouseEvent) => {
      const box = canvas.getBoundingClientRect()
      pointer = { x: event.clientX - box.left, y: event.clientY - box.top }
    }
    const onLeave = (event: MouseEvent) => {
      // A drag fires leave events between children; only leaving the field itself counts.
      if (!(event.relatedTarget instanceof Node && host.contains(event.relatedTarget))) pointer = null
    }
    const onDrop = () => {
      pointer = null
    }

    resize()
    start()
    const sizeObserver = new ResizeObserver(resize)
    sizeObserver.observe(canvas)
    const viewObserver = new IntersectionObserver(([entry]) => {
      visible = Boolean(entry?.isIntersecting)
      start()
    })
    viewObserver.observe(canvas)
    document.addEventListener('visibilitychange', start)
    host.addEventListener('pointermove', onPointer, { passive: true })
    host.addEventListener('pointerleave', onLeave)
    host.addEventListener('dragover', onPointer, { passive: true })
    host.addEventListener('dragleave', onLeave)
    host.addEventListener('drop', onDrop)

    return () => {
      cancelAnimationFrame(frame)
      sizeObserver.disconnect()
      viewObserver.disconnect()
      document.removeEventListener('visibilitychange', start)
      host.removeEventListener('pointermove', onPointer)
      host.removeEventListener('pointerleave', onLeave)
      host.removeEventListener('dragover', onPointer)
      host.removeEventListener('dragleave', onLeave)
      host.removeEventListener('drop', onDrop)
    }
  }, [share, reduced])

  return <canvas ref={canvasRef} aria-hidden className="motion-fade pointer-events-none absolute inset-0 size-full" />
}
