import { useState, useEffect } from 'react'
import {
  Bug, Lightbulb, HelpCircle, Search, Send, Loader2, CheckCircle2,
  ExternalLink, AlertTriangle, Shield, ChevronDown, Info,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { READ_ONLY, isAdmin, isStaff, viewingAs } from '@/lib/session'

const API = '/api'
const inputStyle = { backgroundColor: 'hsl(var(--background))', color: 'hsl(var(--foreground))' }

const CATEGORIES = [
  { id: 'bug', label: 'Bug Report', icon: Bug, color: 'text-red-400' },
  { id: 'feature', label: 'Feature Request', icon: Lightbulb, color: 'text-amber-400' },
  { id: 'question', label: 'Question', icon: HelpCircle, color: 'text-blue-400' },
]

const COMPONENTS = [
  'collectors', 'alerts', 'dashboard', 'tessera', 'cli', 'console',
  'dynamics', 'insights', 'cloud', 'edu', 'network', 'other',
]

const PRIORITIES = ['low', 'normal', 'high', 'critical']

function DuplicateSearch({ onSelect }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [searching, setSearching] = useState(false)

  const search = async () => {
    if (!query.trim()) return
    setSearching(true)
    try {
      const res = await fetch(`${API}/issue/search?query=${encodeURIComponent(query)}`)
      const data = await res.json()
      setResults(data.results || [])
    } catch (e) {
      setResults([])
    } finally {
      setSearching(false)
    }
  }

  return (
    <div className="space-y-3">
      <h3 className="text-sm font-medium">Check for existing issues</h3>
      <div className="flex gap-2">
        <input
          value={query} onChange={e => setQuery(e.target.value)}
          onKeyDown={e => e.key === 'Enter' && search()}
          placeholder="Describe your issue briefly..."
          className="flex-1 rounded-md border border-border px-3 py-2 text-sm"
          style={inputStyle}
        />
        <button onClick={search} disabled={searching || !query.trim()}
          className="flex items-center gap-1.5 px-3 py-2 rounded-md text-sm bg-brand-500 text-white hover:bg-brand-600 disabled:opacity-50">
          {searching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
          Search
        </button>
      </div>
      {results.length > 0 && (
        <div className="rounded-md border border-border divide-y divide-border">
          {results.map((r, i) => (
            <a key={i} href={r.html_url} target="_blank" rel="noopener noreferrer"
              className="flex items-center justify-between px-3 py-2 text-sm hover:bg-muted/30 transition-colors">
              <div>
                <span className="font-medium">#{r.number}</span>
                <span className="ml-2 text-muted-foreground">{r.title}</span>
              </div>
              <ExternalLink className="h-3 w-3 text-muted-foreground shrink-0" />
            </a>
          ))}
        </div>
      )}
    </div>
  )
}

function IssueForm({ sysInfo, config }) {
  const [category, setCategory] = useState('bug')
  const [component, setComponent] = useState('other')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [steps, setSteps] = useState('')
  const [expected, setExpected] = useState('')
  const [actual, setActual] = useState('')
  const [includeSysInfo, setIncludeSysInfo] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)

  const submit = async () => {
    if (!title.trim()) return
    setSubmitting(true)
    setError(null)
    setResult(null)
    try {
      const res = await fetch(`${API}/issue/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title, category, component, description,
          steps_to_reproduce: steps,
          expected_behavior: expected,
          actual_behavior: actual,
          include_sys_info: includeSysInfo,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Submission failed')
      setResult(data)
    } catch (e) {
      setError(e.message)
    } finally {
      setSubmitting(false)
    }
  }

  if (result) {
    return (
      <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-6 text-center space-y-3">
        <CheckCircle2 className="h-10 w-10 text-emerald-500 mx-auto" />
        <h3 className="text-lg font-medium">Issue Created</h3>
        <p className="text-sm text-muted-foreground">Issue #{result.issue_number} has been submitted.</p>
        <a href={result.url} target="_blank" rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-md text-sm bg-brand-500 text-white hover:bg-brand-600">
          View on GitHub <ExternalLink className="h-3.5 w-3.5" />
        </a>
        <div>
          <button onClick={() => { setResult(null); setTitle(''); setDescription(''); setSteps(''); setExpected(''); setActual('') }}
            className="text-xs text-muted-foreground hover:text-foreground">
            Submit another issue
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {/* Category */}
      <div>
        <label className="text-xs text-muted-foreground">Category</label>
        <div className="flex gap-2 mt-1.5">
          {CATEGORIES.map(cat => {
            const Icon = cat.icon
            return (
              <button key={cat.id} onClick={() => setCategory(cat.id)}
                className={cn('flex items-center gap-2 px-3 py-2 rounded-md text-sm border transition-colors',
                  category === cat.id ? 'border-brand-500 bg-brand-500/10 text-foreground' : 'border-border text-muted-foreground hover:border-brand-500/50')}>
                <Icon className={cn('h-4 w-4', cat.color)} />
                {cat.label}
              </button>
            )
          })}
        </div>
      </div>

      {/* Component */}
      <div>
        <label className="text-xs text-muted-foreground">Component</label>
        <select value={component} onChange={e => setComponent(e.target.value)}
          className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle}>
          {COMPONENTS.map(c => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>

      {/* Title */}
      <div>
        <label className="text-xs text-muted-foreground">Title *</label>
        <input value={title} onChange={e => setTitle(e.target.value)}
          placeholder="Brief description of the issue"
          className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
      </div>

      {/* Description */}
      <div>
        <label className="text-xs text-muted-foreground">Description</label>
        <textarea value={description} onChange={e => setDescription(e.target.value)}
          placeholder="Detailed description of the issue or feature request..."
          rows={4}
          className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm resize-y" style={inputStyle} />
      </div>

      {/* Bug-specific fields */}
      {category === 'bug' && (
        <>
          <div>
            <label className="text-xs text-muted-foreground">Steps to Reproduce</label>
            <textarea value={steps} onChange={e => setSteps(e.target.value)}
              placeholder="1. Run nomad status&#10;2. Click on...&#10;3. Observe..."
              rows={3}
              className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm resize-y" style={inputStyle} />
          </div>
          <div className="grid md:grid-cols-2 gap-4">
            <div>
              <label className="text-xs text-muted-foreground">Expected Behavior</label>
              <textarea value={expected} onChange={e => setExpected(e.target.value)}
                placeholder="What should happen?"
                rows={2}
                className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm resize-y" style={inputStyle} />
            </div>
            <div>
              <label className="text-xs text-muted-foreground">Actual Behavior</label>
              <textarea value={actual} onChange={e => setActual(e.target.value)}
                placeholder="What actually happened?"
                rows={2}
                className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm resize-y" style={inputStyle} />
            </div>
          </div>
        </>
      )}

      {/* System info toggle */}
      <div className="flex items-center gap-2">
        <input type="checkbox" checked={includeSysInfo} onChange={e => setIncludeSysInfo(e.target.checked)}
          className="rounded border-border" />
        <label className="text-xs text-muted-foreground">
          Include system information (NØMAÐ version, OS, active collectors, database stats)
        </label>
      </div>

      {/* System info preview */}
      {includeSysInfo && sysInfo && (
        <details className="text-xs">
          <summary className="text-muted-foreground cursor-pointer hover:text-foreground">
            Preview system info
          </summary>
          <pre className="mt-2 p-3 rounded-md bg-muted/50 border border-border overflow-x-auto font-mono text-[11px]"
            style={{ color: 'hsl(var(--foreground))' }}>
            {JSON.stringify(sysInfo, null, 2)}
          </pre>
        </details>
      )}

      {error && (
        <div className="text-sm text-red-400 bg-red-500/10 rounded-md px-3 py-2 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {!config?.github_token_configured && (
        <div className="text-xs text-amber-400 bg-amber-500/10 rounded-md px-3 py-2 flex items-center gap-2">
          <Info className="h-3.5 w-3.5 shrink-0" />
          No GitHub token configured. Set <code className="bg-muted px-1 rounded">github_token_file</code> under <code className="bg-muted px-1 rounded">[issue_reporting]</code> in <code className="bg-muted px-1 rounded">nomad.toml</code> to enable direct submission.
        </div>
      )}

      <button onClick={submit} disabled={submitting || !title.trim() || !config?.github_token_configured || Boolean(viewingAs())}
        title={viewingAs() ? READ_ONLY : undefined}
        className="flex items-center gap-2 px-4 py-2.5 rounded-md text-sm font-medium bg-brand-500 text-white hover:bg-brand-600 disabled:opacity-50">
        {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
        Submit Issue
      </button>
    </div>
  )
}

function SupportForm({ sysInfo, config }) {
  const [subject, setSubject] = useState('')
  const [message, setMessage] = useState('')
  const [priority, setPriority] = useState('normal')
  const [includeSysInfo, setIncludeSysInfo] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState(null)
  const [failure, setFailure] = useState(null)

  // A refused message must not look like a kept one. Earlier, a rejection
  // (too long, or too many in an hour) fell through to the "Saved" panel.
  const submit = async () => {
    if (!subject.trim() || !message.trim()) return
    setSubmitting(true)
    setFailure(null)
    try {
      const res = await fetch(`${API}/issue/support`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ subject, message, priority, include_sys_info: includeSysInfo }),
      })
      const body = await res.json().catch(() => ({}))
      if (res.ok) {
        setResult(body)
      } else if (typeof body.detail === 'string') {
        setFailure(body.detail)
      } else {
        setFailure(`The message was not accepted (HTTP ${res.status}). Check the subject and message, then try again.`)
      }
    } catch (e) {
      setFailure(`The Console could not be reached (${e.message}). Your message was not sent.`)
    } finally {
      setSubmitting(false)
    }
  }

  if (result) {
    return (
      <div className={cn('rounded-lg border p-6 text-center space-y-2',
        result.status === 'sent' ? 'border-emerald-500/30 bg-emerald-500/5' : 'border-amber-500/30 bg-amber-500/5')}>
        <CheckCircle2 className={cn('h-8 w-8 mx-auto', result.status === 'sent' ? 'text-emerald-500' : 'text-amber-500')} />
        <h3 className="text-sm font-medium">{result.status === 'sent' ? 'Message sent' : 'Saved for an administrator'}</h3>
        <p className="text-xs text-muted-foreground">{result.detail}</p>
        <button onClick={() => { setResult(null); setSubject(''); setMessage('') }}
          className="text-xs text-muted-foreground hover:text-foreground">Send another</button>
      </div>
    )
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-xs text-brand-400 bg-brand-500/10 rounded-md px-3 py-2">
        <Shield className="h-3.5 w-3.5 shrink-0" />
        {config?.support_email
          ? <span>Your message goes to <span className="font-medium">{config.support_email}</span>, and replies come back to you.</span>
          : 'No support address is set up here yet, so messages are saved on the server for an administrator.'}
      </div>

      <div className="grid md:grid-cols-2 gap-4">
        <div>
          <label className="text-xs text-muted-foreground">Subject *</label>
          <input value={subject} onChange={e => setSubject(e.target.value)}
            placeholder="Brief subject line" maxLength={200}
            className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle} />
        </div>
        <div>
          <label className="text-xs text-muted-foreground">Priority</label>
          <select value={priority} onChange={e => setPriority(e.target.value)}
            className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm" style={inputStyle}>
            {PRIORITIES.map(p => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
      </div>

      <div>
        <label className="text-xs text-muted-foreground">Message *</label>
        <textarea value={message} onChange={e => setMessage(e.target.value)}
          placeholder="Describe your issue or question..."
          rows={5} maxLength={20000}
          className="w-full mt-1.5 rounded-md border border-border px-3 py-2 text-sm resize-y" style={inputStyle} />
      </div>

      <div className="flex items-center gap-2">
        <input type="checkbox" checked={includeSysInfo} onChange={e => setIncludeSysInfo(e.target.checked)}
          className="rounded border-border" />
        <label className="text-xs text-muted-foreground">Include technical details about this Console (helps support diagnose problems)</label>
      </div>

      {failure && (
        <p className="rounded-md border border-red-500/30 bg-red-500/5 px-3 py-2 text-xs text-red-400">{failure}</p>
      )}

      <button onClick={submit} disabled={submitting || !subject.trim() || !message.trim() || Boolean(viewingAs())}
        title={viewingAs() ? READ_ONLY : undefined}
        className="flex items-center gap-2 px-4 py-2.5 rounded-md text-sm font-medium bg-brand-500 text-white hover:bg-brand-600 disabled:opacity-50">
        {submitting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
        Send to Support
      </button>
    </div>
  )
}

export function IssuePage() {
  // Filing public GitHub issues spends the site's token, so it is for admins.
  // Everyone else contacts this site's own support.
  const admin = isAdmin()
  const [activeTab, setActiveTab] = useState(admin ? 'report' : 'support')
  const [sysInfo, setSysInfo] = useState(null)
  const [config, setConfig] = useState(null)

  useEffect(() => {
    if (isStaff()) {
      fetch(`${API}/issue/info`).then(r => r.ok ? r.json() : null).then(d => setSysInfo(d?.sys_info || null)).catch(() => {})
    }
    fetch(`${API}/issue/config`).then(r => r.ok ? r.json() : null).then(d => setConfig(d)).catch(() => {})
  }, [])

  const tabs = admin ? [
    { id: 'search', label: 'Search', icon: Search },
    { id: 'report', label: 'Report Issue', icon: Bug },
    { id: 'support', label: 'Contact Support', icon: Shield },
  ] : [
    { id: 'support', label: 'Contact Support', icon: Shield },
  ]

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-3">
        <Bug className="h-6 w-6 text-brand-500" />
        <h1 className="text-2xl font-semibold tracking-tight">{admin ? 'Issue Reporting' : 'Contact Support'}</h1>
      </div>

      {/* Tabs */}
      {tabs.length > 1 && (
      <div className="flex gap-1 border-b border-border">
        {tabs.map(tab => {
          const Icon = tab.icon
          return (
            <button key={tab.id} onClick={() => setActiveTab(tab.id)}
              className={cn('flex items-center gap-2 px-4 py-2.5 text-sm font-medium border-b-2 transition-colors -mb-px',
                activeTab === tab.id ? 'border-brand-500 text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground')}>
              <Icon className="h-4 w-4" />
              {tab.label}
            </button>
          )
        })}
      </div>
      )}

      {/* Tab content */}
      <div className="rounded-lg border border-border bg-card p-5">
        {admin && activeTab === 'search' && <DuplicateSearch />}
        {admin && activeTab === 'report' && <IssueForm sysInfo={sysInfo} config={config} />}
        {activeTab === 'support' && <SupportForm sysInfo={sysInfo} config={config} />}
      </div>

      {/* Config status */}
      {admin && config && (
        <div className="text-xs text-muted-foreground flex items-center gap-4">
          <span>Repo: {config.repo}</span>
          <span>Institution: {config.institution}</span>
          <span>Token: {config.github_token_configured ? 'configured' : 'not configured'}</span>
        </div>
      )}
    </div>
  )
}
