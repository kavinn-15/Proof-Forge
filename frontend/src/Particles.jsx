import { useEffect, useRef } from 'react'

export default function Particles({
  className = 'fx',
  count = 80,
  speed = 0.3,
  linkDist = 90,
  linkAlpha = 0.15,
  mouseDist = 120,
  mouseForce = 1.5,
  mixedSize = false,
}) {
  const ref = useRef(null)

  useEffect(() => {
    const c = ref.current
    if (!c) return
    const x = c.getContext('2d')
    let w, h, id
    let m = { x: -999, y: -999 }
    const P = []

    const rs = () => {
      w = c.width = c.offsetWidth
      h = c.height = c.offsetHeight
    }
    rs()

    for (let i = 0; i < count; i++) {
      P.push({
        x: Math.random() * w,
        y: Math.random() * h,
        vx: (Math.random() - 0.5) * speed,
        vy: (Math.random() - 0.5) * speed,
        s: mixedSize && i % 3 === 0 ? 3 : 2,
      })
    }

    const f = () => {
      x.clearRect(0, 0, w, h)
      P.forEach((p, i) => {
        p.x = (p.x + p.vx + w) % w
        p.y = (p.y + p.vy + h) % h
        const dx = p.x - m.x
        const dy = p.y - m.y
        const d = Math.hypot(dx, dy)
        if (d > 0 && d < mouseDist) {
          p.x += (dx / d) * mouseForce
          p.y += (dy / d) * mouseForce
        }
        x.fillStyle = '#c8ff4d'
        x.fillRect(p.x, p.y, p.s, p.s)
        for (let j = i + 1; j < P.length; j++) {
          const q = P[j]
          const e = Math.hypot(p.x - q.x, p.y - q.y)
          if (e < linkDist) {
            x.strokeStyle = `rgba(200,255,77,${linkAlpha * (1 - e / linkDist)})`
            x.beginPath()
            x.moveTo(p.x, p.y)
            x.lineTo(q.x, q.y)
            x.stroke()
          }
        }
      })
      id = requestAnimationFrame(f)
    }
    f()

    const mm = (e) => {
      const b = c.getBoundingClientRect()
      m = { x: e.clientX - b.left, y: e.clientY - b.top }
    }
    addEventListener('mousemove', mm)
    addEventListener('resize', rs)
    return () => {
      cancelAnimationFrame(id)
      removeEventListener('mousemove', mm)
      removeEventListener('resize', rs)
    }
  }, [count, speed, linkDist, linkAlpha, mouseDist, mouseForce, mixedSize])

  return <canvas ref={ref} className={className} />
}
