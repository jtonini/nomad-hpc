import { useState, useEffect, useCallback } from 'react'
import {
  Search,
  BookOpen,
  Code,
  Settings,
  Cpu,
  FileText,
  Lightbulb,
  ChevronRight,
  ArrowLeft,
  Tag,
  FolderOpen,
  Terminal,
} from 'lucide-react'

const API = '/api/reference'

const CATEGORY_META = {
  commands:   { label: 'Commands',   icon: Terminal,   color: 'text-blue-400',   bg: 'bg-blue-500/10' },
  collectors: { label: 'Collectors', icon: Cpu,        color: 'text-green-400',  bg: 'bg-green-500/10' },
  concepts:   { label: 'Concepts',   icon: Lightbulb,  color: 'text-amber-400',  bg: 'bg-amber-500/10' },
  config:     { label: 'Config',     icon: Settings,   color: 'text-purple-400', bg: 'bg-purple-500/10' },
  alerts:     { label: 'Alerts',     icon: FileText,   color: 'text-red-400',    bg: 'bg-red-500/10' },
}

function CategoryBadge({ category }) {
  const meta = CATEGORY_META[category] || { label: category, icon: Tag, color: 'text-muted-foreground', bg: 'bg-muted' }
  const Icon = meta.icon
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${meta.bg} ${meta.color}`}>
      <Icon className="h-3 w-3" />
      {meta.label}
    </span>
  )
}

function TopicCard({ topic, onClick }) {
  return (
    <button
      onClick={() => onClick(topic.key)}
      className="group w-full text-left rounded-lg border border-border bg-card p-4 transition-all hover:border-primary/30 hover:shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 mb-1">
            <span className="font-mono text-sm font-medium text-foreground group-hover:text-primary transition-colors">
              {topic.key}
            </span>
            <CategoryBadge category={topic.category} />
          </div>
          <p className="text-sm text-muted-foreground line-clamp-2">{topic.summary}</p>
        </div>
        <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground/40 group-hover:text-primary transition-colors mt-1" />
      </div>
    </button>
  )
}

function EntryDetail({ entry, children, onNavigate, onBack }) {
  return (
    <div className="space-y-6">
      {/* Header */}
      <div>
        <button
          onClick={onBack}
          className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground transition-colors mb-4"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to topics
        </button>

        <div className="flex items-start gap-3">
          <div className="flex-1">
            <h2 className="text-xl font-semibold text-foreground">{entry.title}</h2>
            <p className="text-sm text-muted-foreground mt-1">{entry.summary}</p>
            <div className="mt-2">
              <CategoryBadge category={entry.category} />
            </div>
          </div>
        </div>
      </div>

      {/* Description */}
      {entry.description && (
        <div className="rounded-lg border border-border bg-card p-4">
          <p className="text-sm text-foreground leading-relaxed">{entry.description}</p>
        </div>
      )}

      {/* Source & Config row */}
      {(entry.source_files.length > 0 || entry.config_section) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {entry.source_files.length > 0 && (
            <div className="rounded-lg border border-border bg-card p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-2 flex items-center gap-1.5">
                <Code className="h-3.5 w-3.5" />
                Source Files
              </h3>
              <div className="space-y-1">
                {entry.source_files.map((f, i) => (
                  <p key={i} className="font-mono text-xs text-foreground">{f}</p>
                ))}
              </div>
            </div>
          )}
          {entry.config_section && (
            <div className="rounded-lg border border-border bg-card p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-2 flex items-center gap-1.5">
                <Settings className="h-3.5 w-3.5" />
                Configuration
              </h3>
              <p className="font-mono text-xs text-foreground mb-2">nomad.toml [{entry.config_section}]</p>
              {entry.config_keys.length > 0 && (
                <div className="space-y-1 mt-2">
                  {entry.config_keys.map((k, i) => (
                    <p key={i} className="text-xs text-muted-foreground">{k}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Mathematical Basis */}
      {entry.math && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3">
            Mathematical Basis
          </h3>
          <pre className="font-mono text-xs text-foreground whitespace-pre-wrap leading-relaxed">
            {entry.math}
          </pre>
        </div>
      )}

      {/* Examples */}
      {entry.examples.length > 0 && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3 flex items-center gap-1.5">
            <Terminal className="h-3.5 w-3.5" />
            Examples
          </h3>
          <div className="space-y-2">
            {entry.examples.map((ex, i) => (
              <pre key={i} className="font-mono text-xs text-green-400 bg-black/20 rounded px-3 py-2 whitespace-pre-wrap">
                {ex}
              </pre>
            ))}
          </div>
        </div>
      )}

      {/* Related & See Also */}
      {(entry.related.length > 0 || entry.see_also.length > 0) && (
        <div className="rounded-lg border border-border bg-card p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3">
            Related
          </h3>
          <div className="flex flex-wrap gap-2">
            {[...new Set([...entry.related, ...entry.see_also])].map((ref, i) => {
              // Clean up display: remove "nomad ref " prefix, "nomad " prefix
              const clean = ref.replace(/^nomad\s+(ref\s+)?/, '')
              return (
                <button
                  key={i}
                  onClick={() => onNavigate(clean)}
                  className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs font-mono text-foreground hover:bg-accent hover:text-accent-foreground transition-colors"
                >
                  {clean}
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* Tags */}
      {entry.tags.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {entry.tags.map((tag, i) => (
            <span key={i} className="rounded-full bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
              {tag}
            </span>
          ))}
        </div>
      )}

      {/* Subtopics */}
      {children.length > 0 && (
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground mb-3">
            Subtopics
          </h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            {children.map((child) => (
              <TopicCard key={child.key} topic={child} onClick={onNavigate} />
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default function ReferencePage() {
  const [topics, setTopics] = useState([])
  const [categories, setCategories] = useState([])
  const [activeCategory, setActiveCategory] = useState(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [searchResults, setSearchResults] = useState(null)
  const [selectedEntry, setSelectedEntry] = useState(null)
  const [selectedChildren, setSelectedChildren] = useState([])
  const [loading, setLoading] = useState(true)

  // Load initial data
  useEffect(() => {
    Promise.all([
      fetch(`${API}/topics`).then(r => r.json()),
      fetch(`${API}/categories`).then(r => r.json()),
    ]).then(([topicsData, catsData]) => {
      setTopics(topicsData.topics || [])
      setCategories(catsData.categories || [])
      setLoading(false)
    }).catch(() => setLoading(false))
  }, [])

  // Search with debounce
  useEffect(() => {
    if (!searchQuery.trim()) {
      setSearchResults(null)
      return
    }
    const timer = setTimeout(() => {
      fetch(`${API}/search?q=${encodeURIComponent(searchQuery)}&max_results=20`)
        .then(r => r.json())
        .then(data => setSearchResults(data.results || []))
        .catch(() => setSearchResults([]))
    }, 250)
    return () => clearTimeout(timer)
  }, [searchQuery])

  const navigateToEntry = useCallback((key) => {
    // Clean up key
    const cleanKey = key.replace(/^nomad\s+(ref\s+)?/, '')
    fetch(`${API}/entry/${encodeURIComponent(cleanKey)}`)
      .then(r => r.json())
      .then(data => {
        if (data.entry) {
          setSelectedEntry(data.entry)
          setSelectedChildren(data.children || [])
          setSearchQuery('')
          setSearchResults(null)
        }
      })
  }, [])

  const goBack = useCallback(() => {
    setSelectedEntry(null)
    setSelectedChildren([])
  }, [])

  // Filter topics by category
  const filteredTopics = activeCategory
    ? topics.filter(t => t.category === activeCategory)
    : topics

  const displayTopics = searchResults || filteredTopics

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <div className="text-muted-foreground">Loading reference...</div>
      </div>
    )
  }

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex items-center justify-center h-10 w-10 rounded-lg bg-primary/10">
            <BookOpen className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-foreground">Reference</h1>
            <p className="text-sm text-muted-foreground">
              {topics.length} topics across {categories.length} categories
            </p>
          </div>
        </div>
      </div>

      {/* Search */}
      {!selectedEntry && (
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search commands, concepts, configuration..."
            className="w-full rounded-lg border border-border bg-card pl-10 pr-4 py-2.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/20 focus:border-primary/30"
          />
          {searchQuery && (
            <span className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-muted-foreground">
              {searchResults ? `${searchResults.length} results` : 'searching...'}
            </span>
          )}
        </div>
      )}

      {/* Detail View */}
      {selectedEntry ? (
        <EntryDetail
          entry={selectedEntry}
          children={selectedChildren}
          onNavigate={navigateToEntry}
          onBack={goBack}
        />
      ) : (
        <>
          {/* Category Filter */}
          {!searchResults && (
            <div className="flex flex-wrap gap-2">
              <button
                onClick={() => setActiveCategory(null)}
                className={`rounded-full px-3 py-1.5 text-xs font-medium transition-colors ${
                  !activeCategory
                    ? 'bg-primary text-primary-foreground'
                    : 'bg-muted text-muted-foreground hover:text-foreground'
                }`}
              >
                All ({topics.length})
              </button>
              {categories.map((cat) => {
                const meta = CATEGORY_META[cat.name]
                return (
                  <button
                    key={cat.name}
                    onClick={() => setActiveCategory(cat.name)}
                    className={`rounded-full px-3 py-1.5 text-xs font-medium transition-colors ${
                      activeCategory === cat.name
                        ? 'bg-primary text-primary-foreground'
                        : 'bg-muted text-muted-foreground hover:text-foreground'
                    }`}
                  >
                    {meta?.label || cat.name} ({cat.count})
                  </button>
                )
              })}
            </div>
          )}

          {/* Results heading for search */}
          {searchResults && (
            <div className="flex items-center justify-between">
              <p className="text-sm text-muted-foreground">
                {searchResults.length} result{searchResults.length !== 1 ? 's' : ''} for "{searchQuery}"
              </p>
              <button
                onClick={() => { setSearchQuery(''); setSearchResults(null) }}
                className="text-xs text-primary hover:underline"
              >
                Clear search
              </button>
            </div>
          )}

          {/* Topic Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {displayTopics.map((topic) => (
              <TopicCard key={topic.key} topic={topic} onClick={navigateToEntry} />
            ))}
          </div>

          {displayTopics.length === 0 && (
            <div className="text-center py-12 text-muted-foreground">
              {searchQuery ? 'No results found.' : 'No topics available.'}
            </div>
          )}
        </>
      )}
    </div>
  )
}
