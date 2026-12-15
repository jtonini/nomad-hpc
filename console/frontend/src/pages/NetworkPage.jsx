import { useState, useEffect, useRef, useMemo } from 'react'
import { endWord } from '@/lib/jobs'
import { useTheme } from '@/hooks/useTheme.jsx'
import { useApi } from '@/hooks/useApi'
import { cn } from '@/lib/utils'
import * as THREE from 'three'
import {
  Network, Loader2, AlertTriangle, BarChart3, Eye, Zap, Info,
} from 'lucide-react'

const STATE_COLORS = {
  COMPLETED: 0x3fb950,
  TIMEOUT: 0xd29922,
  CANCELLED: 0x6e7681,
  FAILED: 0xf85149,
  OUT_OF_MEMORY: 0xa371f7,
  NODE_FAIL: 0xdb6d28,
}

const STATE_CSS = {
  COMPLETED: '#3fb950',
  TIMEOUT: '#d29922',
  CANCELLED: '#6e7681',
  FAILED: '#f85149',
  OUT_OF_MEMORY: '#a371f7',
  NODE_FAIL: '#db6d28',
}

function computeForceLayout(jobs, edges) {
  const n = jobs.length
  const positions = jobs.map(() => ({
    x: (Math.random() - 0.5) * 50 + 25,
    y: (Math.random() - 0.5) * 50 + 25,
    z: (Math.random() - 0.5) * 50 + 25,
  }))

  const area = 50 * 50 * 50
  const k = Math.pow(area / n, 1 / 3) * 0.5
  const iterations = 120
  let temperature = 50
  const cooling = 0.95

  for (let iter = 0; iter < iterations; iter++) {
    const disp = positions.map(() => ({ x: 0, y: 0, z: 0 }))

    // Repulsive forces
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        const dx = positions[i].x - positions[j].x
        const dy = positions[i].y - positions[j].y
        const dz = positions[i].z - positions[j].z
        const dist = Math.sqrt(dx * dx + dy * dy + dz * dz) || 0.01
        const force = (k * k) / dist
        const fx = (dx / dist) * force
        const fy = (dy / dist) * force
        const fz = (dz / dist) * force
        disp[i].x += fx; disp[i].y += fy; disp[i].z += fz
        disp[j].x -= fx; disp[j].y -= fy; disp[j].z -= fz
      }
    }

    // Attractive forces (edges)
    edges.forEach(e => {
      const i = e.source, j = e.target
      if (i >= n || j >= n) return
      const dx = positions[i].x - positions[j].x
      const dy = positions[i].y - positions[j].y
      const dz = positions[i].z - positions[j].z
      const dist = Math.sqrt(dx * dx + dy * dy + dz * dz) || 0.01
      const strength = e.similarity || 1
      const force = (dist * dist / k) * strength
      const fx = (dx / dist) * force
      const fy = (dy / dist) * force
      const fz = (dz / dist) * force
      disp[i].x -= fx; disp[i].y -= fy; disp[i].z -= fz
      disp[j].x += fx; disp[j].y += fy; disp[j].z += fz
    })

    // Apply with temperature
    for (let i = 0; i < n; i++) {
      const mag = Math.sqrt(disp[i].x ** 2 + disp[i].y ** 2 + disp[i].z ** 2) || 0.01
      const scale = Math.min(mag, temperature) / mag
      positions[i].x = Math.max(0, Math.min(50, positions[i].x + disp[i].x * scale))
      positions[i].y = Math.max(0, Math.min(50, positions[i].y + disp[i].y * scale))
      positions[i].z = Math.max(0, Math.min(50, positions[i].z + disp[i].z * scale))
    }
    temperature *= cooling
  }

  return positions
}

function ThreeCanvas({ jobs, edges, featureStats, viewMode, axisX, axisY, axisZ }) {
  const { theme } = useTheme()
  const containerRef = useRef(null)
  const tooltipRef = useRef(null)

  const forcePositions = useMemo(() => {
    if (viewMode === 'force' && jobs && edges) {
      return computeForceLayout(jobs, edges)
    }
    return null
  }, [jobs, edges, viewMode])

  const getPosition = (job, index) => {
    if (viewMode === 'force' && forcePositions) {
      return forcePositions[index]
    }
    const normalize = (val, feat) => {
      const s = featureStats?.[feat]
      if (!s || s.max === s.min) return 25
      return ((val - s.min) / (s.max - s.min)) * 50
    }
    return {
      x: normalize(job[axisX] || 0, axisX),
      y: normalize(job[axisY] || 0, axisY),
      z: normalize(job[axisZ] || 0, axisZ),
    }
  }

  useEffect(() => {
    if (!containerRef.current || !jobs || !edges) return

    const container = containerRef.current
    const width = container.clientWidth
    const height = container.clientHeight

    // Scene
    const scene = new THREE.Scene()
    const isDark = theme === 'dark'; scene.background = new THREE.Color(isDark ? 0x0a0a0f : 0xf8f9fa)

    const camera = new THREE.PerspectiveCamera(60, width / height, 0.1, 1000)
    camera.position.set(80, 80, 80)
    camera.lookAt(25, 25, 25)

    const renderer = new THREE.WebGLRenderer({ antialias: true })
    renderer.setSize(width, height)
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    container.innerHTML = ''
    container.appendChild(renderer.domElement)

    // Tooltip
    const tooltip = document.createElement('div')
    tooltip.style.cssText = `
      position: absolute; background: rgba(10,10,15,0.95); border: 1px solid #30363d;
      border-radius: 8px; padding: 10px 14px; font-size: 12px; color: #e6edf3;
      pointer-events: none; display: none; z-index: 1000; max-width: 260px;
      font-family: system-ui, sans-serif; box-shadow: 0 8px 24px rgba(0,0,0,0.5);
    `
    container.appendChild(tooltip)
    tooltipRef.current = tooltip

    // Grid
    const grid = new THREE.GridHelper(100, 20, isDark ? 0x30363d : 0xd1d5db, isDark ? 0x1a1a24 : 0xe5e7eb)
    scene.add(grid)

    // Axes
    const axesMat = new THREE.LineBasicMaterial({ color: 0x6e7681 })
    ;[[60, 0, 0], [0, 60, 0], [0, 0, 60]].forEach(([x, y, z]) => {
      const geo = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0), new THREE.Vector3(x, y, z)
      ])
      scene.add(new THREE.Line(geo, axesMat))
    })

    // Nodes
    const nodeGeo = new THREE.SphereGeometry(1.1, 14, 14)
    const nodeGroup = new THREE.Group()
    jobs.forEach((job, i) => {
      // "CANCELLED by 1234" is CANCELLED; a state with no colour is grey,
      // not the red of a failure.
      const color = STATE_COLORS[String(job.state || '').split(' ')[0]] ?? 0x8b949e
      const mat = new THREE.MeshBasicMaterial({ color })
      const mesh = new THREE.Mesh(nodeGeo, mat)
      const pos = getPosition(job, i)
      mesh.position.set(pos.x, pos.y, pos.z)
      mesh.userData = { index: i, job, originalColor: color }
      nodeGroup.add(mesh)
    })
    scene.add(nodeGroup)

    // Edges
    const edgeGroup = new THREE.Group()
    edges.forEach(e => {
      if (e.source >= jobs.length || e.target >= jobs.length) return
      const p1 = getPosition(jobs[e.source], e.source)
      const p2 = getPosition(jobs[e.target], e.target)
      const geo = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(p1.x, p1.y, p1.z),
        new THREE.Vector3(p2.x, p2.y, p2.z),
      ])
      const mat = new THREE.LineBasicMaterial({ color: 0x58a6ff, transparent: true, opacity: 0.12 })
      edgeGroup.add(new THREE.Line(geo, mat))
    })
    scene.add(edgeGroup)

    // Orbit controls (manual)
    let isDragging = false
    let prevX = 0, prevY = 0
    let theta = Math.PI / 4, phi = Math.PI / 4, radius = 100
    const target = new THREE.Vector3(25, 25, 25)

    const updateCamera = () => {
      camera.position.x = target.x + radius * Math.sin(phi) * Math.cos(theta)
      camera.position.y = target.y + radius * Math.cos(phi)
      camera.position.z = target.z + radius * Math.sin(phi) * Math.sin(theta)
      camera.lookAt(target)
    }
    updateCamera()

    const onDown = (e) => { isDragging = true; prevX = e.clientX; prevY = e.clientY }
    const onUp = () => { isDragging = false }
    const onMove = (e) => {
      if (!isDragging) return
      theta += (e.clientX - prevX) * 0.01
      phi = Math.max(0.1, Math.min(Math.PI - 0.1, phi - (e.clientY - prevY) * 0.01))
      prevX = e.clientX; prevY = e.clientY
      updateCamera()
    }
    const onWheel = (e) => { e.preventDefault();
      radius = Math.max(30, Math.min(300, radius + e.deltaY * 0.1))
      updateCamera()
    }

    renderer.domElement.addEventListener('mousedown', onDown)
    renderer.domElement.addEventListener('mouseup', onUp)
    renderer.domElement.addEventListener('mousemove', onMove)
    renderer.domElement.addEventListener('wheel', onWheel, { passive: false })

    // Raycaster for hover
    const raycaster = new THREE.Raycaster()
    const mouse = new THREE.Vector2()
    let hoveredMesh = null

    const onHover = (e) => {
      const rect = container.getBoundingClientRect()
      mouse.x = ((e.clientX - rect.left) / rect.width) * 2 - 1
      mouse.y = -((e.clientY - rect.top) / rect.height) * 2 + 1
      raycaster.setFromCamera(mouse, camera)
      const intersects = raycaster.intersectObjects(nodeGroup.children)

      if (hoveredMesh) {
        hoveredMesh.material.color.setHex(hoveredMesh.userData.originalColor)
        hoveredMesh.scale.set(1, 1, 1)
        hoveredMesh = null
      }

      if (intersects.length > 0) {
        hoveredMesh = intersects[0].object
        hoveredMesh.material.color.setHex(0xffffff)
        hoveredMesh.scale.set(1.8, 1.8, 1.8)
        const j = hoveredMesh.userData.job
        tooltip.style.display = 'block'
        tooltip.style.left = (e.clientX - rect.left + 15) + 'px'
        tooltip.style.top = (e.clientY - rect.top - 10) + 'px'
        tooltip.innerHTML = `
          <div style="font-weight:600;margin-bottom:4px">${j.job_name || j.job_id}</div>
          <div>User: ${j.user_name} · ${j.partition}</div>
          <div>State: <span style="color:${STATE_CSS[String(j.state || '').split(' ')[0]] || '#8b949e'}">${j.state}</span></div>
          <div>CPUs: ${j.req_cpus} · Mem: ${j.req_mem_mb}MB</div>
          <div>CPU Util: ${j.avg_cpu_percent?.toFixed(0) || '—'}% · Health: ${j.health_score?.toFixed(2) || '—'}</div>
        `
      } else {
        tooltip.style.display = 'none'
      }
    }
    renderer.domElement.addEventListener('mousemove', onHover)

    // Animate
    let animId
    const animate = () => {
      animId = requestAnimationFrame(animate)
      renderer.render(scene, camera)
    }
    animate()

    // Resize
    const onResize = () => {
      const w = container.clientWidth, h = container.clientHeight
      camera.aspect = w / h
      camera.updateProjectionMatrix()
      renderer.setSize(w, h)
    }
    window.addEventListener('resize', onResize)

    return () => {
      cancelAnimationFrame(animId)
      window.removeEventListener('resize', onResize)
      renderer.dispose()
    }
  }, [jobs, edges, viewMode, axisX, axisY, axisZ, forcePositions, theme])

  return <div ref={containerRef} className="w-full h-full relative" />
}

export function NetworkPage() {
  const { theme } = useTheme()
  const [viewMode, setViewMode] = useState('force')
  const [showStats, setShowStats] = useState(false)
  const [limit, setLimit] = useState(200)
  const [threshold, setThreshold] = useState(0.5)

  const { data, loading, error } = useApi(`/network/data?limit=${limit}&threshold=${threshold}`)

  const jobs = data?.jobs || []
  const edges = data?.edges || []
  const stats = data?.stats || {}
  const featureStats = data?.feature_stats || {}
  const suggestedAxes = data?.suggested_axes || ['runtime_seconds', 'req_cpus', 'avg_cpu_percent']

  const [axisX, setAxisX] = useState(suggestedAxes[0])
  const [axisY, setAxisY] = useState(suggestedAxes[1])
  const [axisZ, setAxisZ] = useState(suggestedAxes[2])

  useEffect(() => {
    if (suggestedAxes.length >= 3) {
      setAxisX(suggestedAxes[0])
      setAxisY(suggestedAxes[1])
      setAxisZ(suggestedAxes[2])
    }
  }, [data])

  const featureOptions = Object.keys(featureStats).sort()

  // Job state counts
  const stateCounts = {}
  jobs.forEach(j => { stateCounts[j.state] = (stateCounts[j.state] || 0) + 1 })

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin mr-2" />
        Building similarity network...
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex items-center justify-center h-64 text-destructive">
        <AlertTriangle className="h-5 w-5 mr-2" /> {error}
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <Network className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Job similarity</h1>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap items-center gap-3">
        {/* View mode */}
        <div className="flex rounded-md border border-border overflow-hidden">
          {['force', 'axes'].map(m => (
            <button
              key={m}
              onClick={() => setViewMode(m)}
              className={cn(
                'px-3 py-1.5 text-xs font-medium transition-colors',
                viewMode === m ? 'bg-brand-500 text-white' : 'bg-card text-muted-foreground hover:bg-muted'
              )}
            >
              {m === 'force' ? '3D Force' : 'Axes'}
            </button>
          ))}
        </div>

        {/* Axis selectors (only in axes mode) */}
        {viewMode === 'axes' && featureOptions.length > 0 && (
          <div className="flex items-center gap-2 text-xs">
            <span className="text-muted-foreground">X:</span>
            <select value={axisX} onChange={e => setAxisX(e.target.value)}
              className="rounded border border-border bg-card px-2 py-1 text-xs" style={{ color: 'hsl(var(--foreground))' }}>
              {featureOptions.map(f => <option key={f} value={f}>{f.replace(/_/g, ' ')}</option>)}
            </select>
            <span className="text-muted-foreground">Y:</span>
            <select value={axisY} onChange={e => setAxisY(e.target.value)}
              className="rounded border border-border bg-card px-2 py-1 text-xs" style={{ color: 'hsl(var(--foreground))' }}>
              {featureOptions.map(f => <option key={f} value={f}>{f.replace(/_/g, ' ')}</option>)}
            </select>
            <span className="text-muted-foreground">Z:</span>
            <select value={axisZ} onChange={e => setAxisZ(e.target.value)}
              className="rounded border border-border bg-card px-2 py-1 text-xs" style={{ color: 'hsl(var(--foreground))' }}>
              {featureOptions.map(f => <option key={f} value={f}>{f.replace(/_/g, ' ')}</option>)}
            </select>
          </div>
        )}

        {/* Stats toggle */}
        <button
          onClick={() => setShowStats(!showStats)}
          className={cn('flex items-center gap-1 px-2 py-1.5 rounded text-xs border transition-colors',
            showStats ? 'border-brand-500 text-brand-400' : 'border-border text-muted-foreground hover:border-brand-500'
          )}
        >
          <BarChart3 className="h-3 w-3" /> Stats
        </button>

        <span className="ml-auto text-xs text-muted-foreground">
          The {jobs.length} jobs that ended last · {edges.length} links: each job to its {data?.stats?.nearest || 6} most similar
          {data?.stats?.links_above_threshold ? ` (of ${data.stats.links_above_threshold.toLocaleString()} pairs above ${threshold})` : ''}
        </span>
      </div>

      {/* Stats panel */}
      {showStats && (
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-2">
          {Object.entries(stateCounts).sort((a, b) => b[1] - a[1]).map(([state, count]) => (
            <div key={state} className="rounded-md border border-border p-2 text-center">
              <div className="flex items-center justify-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: STATE_CSS[state] || '#6b7280' }} />
                <span className="text-xs">{endWord(state)}</span>
              </div>
              <div className="text-lg font-semibold mt-0.5">{count}</div>
            </div>
          ))}
          {stats.avg_similarity != null && (
            <div className="rounded-md border border-border p-2 text-center">
              <div className="text-xs text-muted-foreground">Avg Similarity</div>
              <div className="text-lg font-semibold">{stats.avg_similarity?.toFixed(3)}</div>
            </div>
          )}
          {stats.edge_density != null && (
            <div className="rounded-md border border-border p-2 text-center">
              <div className="text-xs text-muted-foreground">Edge Density</div>
              <div className="text-lg font-semibold">{(stats.edge_density * 100)?.toFixed(1)}%</div>
            </div>
          )}
        </div>
      )}

      {/* Legend */}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-muted-foreground">
        {Object.entries(STATE_CSS).map(([state, color]) => (
          <span key={state} className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
            {endWord(state)}
          </span>
        ))}
      </div>

      {/* 3D Canvas */}
      <div className="rounded-lg border border-border bg-card overflow-hidden" style={{ height: '600px' }}>
        <ThreeCanvas
          jobs={jobs}
          edges={edges}
          featureStats={featureStats}
          viewMode={viewMode}
          axisX={axisX}
          axisY={axisY}
          axisZ={axisZ}
        />
      </div>

      <div className="flex items-center gap-2 text-[12px] text-muted-foreground">
        <Info className="h-3 w-3" />
        Drag to rotate · Scroll to zoom · Hover for job details ·
        Simpson similarity (Vilhena &amp; Antonelli bipartite approach)
      </div>
    </div>
  )
}
