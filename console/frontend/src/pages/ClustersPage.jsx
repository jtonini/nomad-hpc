import { useState, useCallback } from 'react'
import { useApi } from '@/hooks/useApi'
import { NavLink } from 'react-router-dom'
import {
  Server, Plus, Trash2, CheckCircle2, XCircle, Loader2,
  AlertTriangle, Wifi, Terminal, Clock, Download,
  Database, ArrowRight, SquareTerminal,
} from 'lucide-react'
import { cn } from '@/lib/utils'

const API = '/api'

const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }

function AddClusterForm({ onAdded }) {
  const [name, setName] = useState('')
  const [hostname, setHostname] = useState('')
  const [username, setUsername] = useState('')
  const [port, setPort] = useState('22')
  const [jumpHost, setJumpHost] = useState('')
  const [dbPath, setDbPath] = useState('~/nomad.db')
  const [description, setDescription] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState(null)

  const handleSubmit = async () => {
    if (!name || !hostname || !username) return
    setSaving(true); setError(null)
    try {
      const res = await fetch(`${API}/clusters/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name, hostname, username, port: parseInt(port),
          jump_host: jumpHost || null, db_path: dbPath, description,
        }),
      })
      if (!res.ok) throw new Error('Failed to add cluster')
      setName(''); setHostname(''); setUsername(''); setPort('22')
      setJumpHost(''); setDbPath('~/nomad.db'); setDescription('')
      onAdded()
    } catch (err) { setError(err.message) }
    finally { setSaving(false) }
  }

  return (
    <div className="rounded-lg border border-border bg-card p-5 space-y-4">
      <h3 className="text-sm font-medium flex items-center gap-2">
        <Plus className="h-4 w-4 text-brand-500" /> Add Cluster
      </h3>
      <div className="grid md:grid-cols-2 gap-3">
        <div>
          <label className="text-xs text-muted-foreground">Name *</label>
          <input value={name} onChange={e => setName(e.target.value)} placeholder="e.g. Production HPC"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">Hostname *</label>
          <input value={hostname} onChange={e => setHostname(e.target.value)} placeholder="e.g. cluster.example.edu"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">Username *</label>
          <input value={username} onChange={e => setUsername(e.target.value)} placeholder="e.g. admin"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">SSH Port</label>
          <input value={port} onChange={e => setPort(e.target.value)} placeholder="22"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">Jump Host (optional)</label>
          <input value={jumpHost} onChange={e => setJumpHost(e.target.value)} placeholder="e.g. gateway.example.edu"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">Database Path</label>
          <input value={dbPath} onChange={e => setDbPath(e.target.value)} placeholder="~/nomad.db"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div className="md:col-span-2">
          <label className="text-xs text-muted-foreground">Description</label>
          <input value={description} onChange={e => setDescription(e.target.value)} placeholder="e.g. Main research cluster, 200 nodes"
            className="w-full mt-1 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
      </div>
      {error && <div className="text-xs text-destructive">{error}</div>}
      <button onClick={handleSubmit} disabled={saving || !name || !hostname || !username}
        className="flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium bg-brand-500 text-white hover:bg-brand-600 disabled:opacity-50">
        {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add Cluster
      </button>
    </div>
  )
}

// Commands on the clusters used to be typed here and sent over ssh with the
// Console's own key. They are now nomad's actions: a fixed list, run on the
// hub or through each site's agent, with checked parameters.
function ActionsPointer({ clusterName }) {
  return (
    <div className="rounded-lg border border-border bg-card p-4 flex items-center gap-3">
      <SquareTerminal className="h-4 w-4 text-brand-500 shrink-0" />
      <div className="text-xs text-muted-foreground">
        To run nomad commands on {clusterName}, use{' '}
        <NavLink to="/actions" className="text-foreground underline">Actions</NavLink>: nomad&apos;s own list of
        commands, on the hub or through each site&apos;s agent, with their parameters checked.
      </div>
    </div>
  )
}

function ClusterCard({ cluster, onTest, onDelete, onSync, testing, syncing, onSelect, isSelected }) {
  const statusIcon = {
    connected: <CheckCircle2 className="h-4 w-4 text-emerald-500" />,
    failed: <XCircle className="h-4 w-4 text-red-500" />,
    timeout: <Clock className="h-4 w-4 text-amber-500" />,
    error: <AlertTriangle className="h-4 w-4 text-red-500" />,
  }

  const statusColor = {
    connected: 'border-emerald-500/30 bg-emerald-500/5',
    failed: 'border-red-500/30 bg-red-500/5',
    timeout: 'border-amber-500/30 bg-amber-500/5',
  }

  return (
    <div className={cn(
      'rounded-lg border bg-card p-4 transition-colors cursor-pointer',
      isSelected ? 'ring-2 ring-brand-500 ring-offset-1 ring-offset-background' : '',
      cluster.last_status ? statusColor[cluster.last_status] || 'border-border' : 'border-border'
    )} onClick={() => onSelect(isSelected ? null : cluster.id)}>
      <div className="flex items-start justify-between">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Server className="h-4 w-4 text-brand-500" />
            <span className="text-sm font-medium">{cluster.name}</span>
            {cluster.last_status && statusIcon[cluster.last_status]}
          </div>
          <div className="text-xs text-muted-foreground">
            {cluster.username}@{cluster.hostname}:{cluster.port || 22}
            {cluster.jump_host && ` (via ${cluster.jump_host})`}
          </div>
          {cluster.description && <div className="text-xs text-muted-foreground">{cluster.description}</div>}
          <div className="text-[10px] text-muted-foreground">
            DB: <code className="bg-muted px-1 rounded">{cluster.db_path}</code>
          </div>
        </div>
        <div className="flex items-center gap-1.5" onClick={e => e.stopPropagation()}>
          <button onClick={() => onSync(cluster.id)} disabled={syncing === cluster.id}
            className="flex items-center gap-1 px-2 py-1.5 rounded-md text-xs border border-border hover:border-brand-500 transition-colors disabled:opacity-50"
            title="Sync database">
            {syncing === cluster.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Download className="h-3 w-3" />}
            Sync
          </button>
          <button onClick={() => onTest(cluster.id)} disabled={testing === cluster.id}
            className="flex items-center gap-1 px-2 py-1.5 rounded-md text-xs border border-border hover:border-brand-500 transition-colors disabled:opacity-50">
            {testing === cluster.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Wifi className="h-3 w-3" />}
            Test
          </button>
          <button onClick={() => onDelete(cluster.id, cluster.name)}
            className="flex items-center gap-1 px-2 py-1.5 rounded-md text-xs border border-border hover:border-red-500 hover:text-red-400 transition-colors">
            <Trash2 className="h-3 w-3" />
          </button>
        </div>
      </div>

      {/* Sync/test info */}
      <div className="mt-3 pt-3 border-t border-border flex items-center gap-4 text-[10px] text-muted-foreground">
        {cluster.last_tested && (
          <span>Tested: {new Date(cluster.last_tested).toLocaleString()} —{' '}
            <span className={cluster.last_status === 'connected' ? 'text-emerald-400' : 'text-red-400'}>
              {cluster.last_status}
            </span>
          </span>
        )}
        {cluster.synced ? (
          <span className="flex items-center gap-1">
            <Database className="h-3 w-3 text-emerald-400" />
            Synced {cluster.synced_at ? new Date(cluster.synced_at).toLocaleString() : ''}
          </span>
        ) : (
          <span className="text-amber-400">Not synced — click Sync to pull database</span>
        )}
      </div>
    </div>
  )
}

function TestResultModal({ result, onClose }) {
  if (!result) return null
  const d = result.detail || {}
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50" onClick={onClose}>
      <div className="rounded-lg border border-border bg-card p-6 max-w-md w-full mx-4 space-y-3" onClick={e => e.stopPropagation()}>
        <h3 className="text-sm font-medium flex items-center gap-2">
          {result.status === 'connected' ? <CheckCircle2 className="h-5 w-5 text-emerald-500" /> : <XCircle className="h-5 w-5 text-red-500" />}
          Connection {result.status === 'connected' ? 'Successful' : 'Failed'}
        </h3>
        {d.connected && (
          <div className="space-y-2 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">Remote hostname</span><span className="font-medium">{d.remote_hostname}</span></div>
            <div className="flex justify-between"><span className="text-muted-foreground">NØMAÐ installed</span><span className={d.has_nomad ? 'text-emerald-400 font-medium' : 'text-amber-400 font-medium'}>{d.has_nomad ? 'Yes' : 'No'}</span></div>
            {d.nomad_path && <div className="flex justify-between"><span className="text-muted-foreground">Path</span><code className="text-xs bg-muted px-1 rounded">{d.nomad_path}</code></div>}
          </div>
        )}
        {d.error && <div className="text-xs text-red-400 bg-red-500/10 rounded-md px-3 py-2 font-mono">{d.error}</div>}
        <button onClick={onClose} className="w-full mt-2 px-4 py-2 rounded-md text-sm bg-brand-500 text-white hover:bg-brand-600">Close</button>
      </div>
    </div>
  )
}

function SyncResultModal({ result, onClose }) {
  if (!result) return null
  return (
    <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50" onClick={onClose}>
      <div className="rounded-lg border border-border bg-card p-6 max-w-md w-full mx-4 space-y-3" onClick={e => e.stopPropagation()}>
        <h3 className="text-sm font-medium flex items-center gap-2">
          {result.status === 'synced' ? <CheckCircle2 className="h-5 w-5 text-emerald-500" /> : <XCircle className="h-5 w-5 text-red-500" />}
          {result.status === 'synced' ? 'Database Synced' : 'Sync Failed'}
        </h3>
        {result.status === 'synced' && (
          <div className="space-y-2 text-sm">
            <div className="flex justify-between"><span className="text-muted-foreground">Size</span><span className="font-medium">{result.size_mb} MB</span></div>
            <div className="text-xs text-muted-foreground">You can now switch to this cluster using the dropdown in the header.</div>
          </div>
        )}
        {result.error && <div className="text-xs text-red-400 bg-red-500/10 rounded-md px-3 py-2 font-mono">{result.error}</div>}
        <button onClick={onClose} className="w-full mt-2 px-4 py-2 rounded-md text-sm bg-brand-500 text-white hover:bg-brand-600">Close</button>
      </div>
    </div>
  )
}

export function ClustersPage() {
  const { data, loading, error, refetch } = useApi('/clusters/')
  const [testing, setTesting] = useState(null)
  const [syncing, setSyncing] = useState(null)
  const [testResult, setTestResult] = useState(null)
  const [syncResult, setSyncResult] = useState(null)
  const [showAdd, setShowAdd] = useState(false)
  const [selectedCluster, setSelectedCluster] = useState(null)

  const handleTest = useCallback(async (clusterId) => {
    setTesting(clusterId); setTestResult(null)
    try {
      const res = await fetch(`${API}/clusters/${clusterId}/test`, { method: 'POST' })
      setTestResult(await res.json()); refetch()
    } catch (err) { setTestResult({ status: 'error', detail: { connected: false, error: err.message } }) }
    finally { setTesting(null) }
  }, [refetch])

  const handleSync = useCallback(async (clusterId) => {
    setSyncing(clusterId); setSyncResult(null)
    try {
      const res = await fetch(`${API}/clusters/${clusterId}/sync`, { method: 'POST' })
      setSyncResult(await res.json()); refetch()
    } catch (err) { setSyncResult({ status: 'failed', error: err.message }) }
    finally { setSyncing(null) }
  }, [refetch])

  const handleDelete = useCallback(async (clusterId, name) => {
    if (!confirm(`Remove cluster "${name}"?`)) return
    try { await fetch(`${API}/clusters/${clusterId}`, { method: 'DELETE' }); refetch() }
    catch (err) { alert('Failed to delete: ' + err.message) }
  }, [refetch])

  const clusters = data?.clusters || []
  const selectedConf = clusters.find(c => c.id === selectedCluster)

  if (loading) {
    return <div className="flex items-center justify-center h-64 text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading clusters...</div>
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Server className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">Cluster Management</h1>
        <button onClick={() => setShowAdd(!showAdd)}
          className={cn('ml-auto flex items-center gap-1.5 px-3 py-1.5 rounded-md text-sm font-medium transition-colors',
            showAdd ? 'bg-muted text-muted-foreground' : 'bg-brand-500 text-white hover:bg-brand-600')}>
          <Plus className="h-4 w-4" /> {showAdd ? 'Cancel' : 'Add Cluster'}
        </button>
      </div>

      {showAdd && <AddClusterForm onAdded={() => { refetch(); setShowAdd(false) }} />}

      {clusters.length === 0 ? (
        <div className="rounded-lg border border-dashed border-border p-12 text-center">
          <Server className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
          <h3 className="text-sm font-medium">No clusters configured</h3>
          <p className="text-xs text-muted-foreground mt-1">Add a cluster to start monitoring.</p>
          {!showAdd && (
            <button onClick={() => setShowAdd(true)}
              className="mt-4 px-4 py-2 rounded-md text-sm bg-brand-500 text-white hover:bg-brand-600">
              Add Your First Cluster
            </button>
          )}
        </div>
      ) : (
        <div className="grid md:grid-cols-2 gap-4">
          {clusters.map(c => (
            <ClusterCard key={c.id} cluster={c}
              onTest={handleTest} onDelete={handleDelete} onSync={handleSync}
              testing={testing} syncing={syncing}
              onSelect={setSelectedCluster} isSelected={selectedCluster === c.id} />
          ))}
        </div>
      )}

      {/* Commands on the selected cluster: see Actions */}
      {selectedConf && <ActionsPointer clusterName={selectedConf.name} />}

      <TestResultModal result={testResult} onClose={() => setTestResult(null)} />
      <SyncResultModal result={syncResult} onClose={() => setSyncResult(null)} />

      <div className="text-xs text-muted-foreground flex items-center gap-2">
        <Terminal className="h-3 w-3" />
        SSH key auth required. Sync pulls the remote database locally. Switch clusters via the header dropdown.
      </div>
    </div>
  )
}
