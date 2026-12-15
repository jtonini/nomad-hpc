// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
/**
 * NØMAÐ Console — ProjectHealthCard
 *
 * Read-only codebase health summary for the Settings page.
 * Displays nomad dev check results: module registration, test coverage,
 * code quality, and architecture consistency.
 *
 * Fetch from: GET /api/project-health/
 *             GET /api/project-health/version
 */

import React, { useState, useEffect } from 'react';
import {
  CheckCircle2, AlertTriangle, XCircle, Info,
  RefreshCw, GitBranch, Package, ChevronDown, ChevronUp,
} from 'lucide-react';

const STATUS_CONFIG = {
  pass:    { icon: CheckCircle2, color: 'text-emerald-500', bg: 'bg-emerald-500/10' },
  warning: { icon: AlertTriangle, color: 'text-amber-500',  bg: 'bg-amber-500/10' },
  error:   { icon: XCircle,      color: 'text-red-500',     bg: 'bg-red-500/10' },
  info:    { icon: Info,          color: 'text-blue-500',    bg: 'bg-blue-500/10' },
};

function StatusIcon({ status, size = 16 }) {
  const config = STATUS_CONFIG[status] || STATUS_CONFIG.info;
  const Icon = config.icon;
  return <Icon size={size} className={config.color} />;
}

function CategorySection({ name, items }) {
  const [expanded, setExpanded] = useState(false);
  const hasIssues = items.some(i => i.status === 'warning' || i.status === 'error');

  // Show collapsed by default, auto-expand if there are issues
  const showItems = expanded || hasIssues;
  const nonPassItems = items.filter(i => i.status !== 'pass');
  const passCount = items.filter(i => i.status === 'pass').length;

  return (
    <div className="border-b border-border last:border-0 py-3">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex items-center justify-between w-full text-left group"
      >
        <span className="text-sm font-medium text-foreground">{name}</span>
        <div className="flex items-center gap-2">
          {passCount > 0 && (
            <span className="text-xs text-emerald-500">{passCount} passed</span>
          )}
          {nonPassItems.length > 0 && (
            <span className="text-xs text-amber-500">{nonPassItems.length} {nonPassItems.length === 1 ? "issue" : "issues"}</span>
          )}
          {expanded ? (
            <ChevronUp size={14} className="text-muted-foreground" />
          ) : (
            <ChevronDown size={14} className="text-muted-foreground" />
          )}
        </div>
      </button>

      {showItems && (
        <div className="mt-2 space-y-1.5 pl-1">
          {(expanded ? items : nonPassItems).map((item, idx) => (
            <div key={idx} className="flex items-start gap-2">
              <StatusIcon status={item.status} size={14} />
              <div className="flex-1 min-w-0">
                <span className="text-xs text-muted-foreground">{item.description}</span>
                {item.details && (
                  <p className="text-xs text-muted-foreground/70 mt-0.5 truncate">
                    {item.details.split('\n')[0]}
                  </p>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function ProjectHealthCard() {
  const [health, setHealth] = useState(null);
  const [version, setVersion] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthRes, versionRes] = await Promise.all([
        fetch('/api/project-health/'),
        fetch('/api/project-health/version'),
      ]);
      setHealth(await healthRes.json());
      setVersion(await versionRes.json());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { fetchData(); }, []);

  if (loading) {
    return (
      <div className="rounded-lg border border-border bg-card p-6">
        <div className="animate-pulse space-y-3">
          <div className="h-5 w-40 bg-muted rounded" />
          <div className="h-4 w-full bg-muted rounded" />
          <div className="h-4 w-3/4 bg-muted rounded" />
        </div>
      </div>
    );
  }

  // No repository on this server (a production Console): nothing to show,
  // rather than a card saying so above every Settings page.
  if (!error && health?.status === 'unavailable') return null;

  if (error || !health || health.status === 'unavailable') {
    return (
      <div className="rounded-lg border border-border bg-card p-6">
        <div className="flex items-center justify-between mb-3">
          <h3 className="text-sm font-semibold text-foreground">Project health</h3>
        </div>
        <p className="text-xs text-muted-foreground">
          {health?.message || error || 'Unable to load project health data.'}
        </p>
      </div>
    );
  }

  const { summary, categories, items } = health;
  const totalChecks = Object.values(summary).reduce((a, b) => a + b, 0);
  const isHealthy = summary.error === 0;

  // Group items by category
  const grouped = {};
  for (const item of items) {
    if (!grouped[item.category]) grouped[item.category] = [];
    grouped[item.category].push(item);
  }

  return (
    <div className="rounded-lg border border-border bg-card">
      {/* Header */}
      <div className="flex items-center justify-between p-4 pb-3 border-b border-border">
        <div className="flex items-center gap-3">
          <div className={`p-2 rounded-lg ${isHealthy ? 'bg-emerald-500/10' : 'bg-amber-500/10'}`}>
            {isHealthy ? (
              <CheckCircle2 size={20} className="text-emerald-500" />
            ) : (
              <AlertTriangle size={20} className="text-amber-500" />
            )}
          </div>
          <div>
            <h3 className="text-sm font-semibold text-foreground">Project health</h3>
            <p className="text-xs text-muted-foreground">
              {totalChecks} checks &middot;{' '}
              {summary.pass} passed
              {summary.warning > 0 && ` \u00b7 ${summary.warning} warnings`}
              {summary.error > 0 && ` \u00b7 ${summary.error} errors`}
            </p>
          </div>
        </div>
        <button
          onClick={fetchData}
          className="p-1.5 rounded-md hover:bg-muted transition-colors"
          title="Refresh"
        >
          <RefreshCw size={14} className="text-muted-foreground" />
        </button>
      </div>

      {/* Version info */}
      {version && (
        <div className="flex items-center gap-4 px-4 py-2.5 border-b border-border bg-muted/30">
          <div className="flex items-center gap-1.5">
            <Package size={12} className="text-muted-foreground" />
            <span className="text-xs text-muted-foreground">v{version.version}</span>
          </div>
          <div className="flex items-center gap-1.5">
            <GitBranch size={12} className="text-muted-foreground" />
            <span className="text-xs text-muted-foreground">{version.branch}</span>
          </div>
          {version.last_commit && (
            <span className="text-xs text-muted-foreground truncate flex-1">
              {version.last_commit}
            </span>
          )}
        </div>
      )}

      {/* Category breakdown */}
      <div className="px-4">
        {Object.entries(grouped).map(([category, catItems]) => (
          <CategorySection key={category} name={category} items={catItems} />
        ))}
      </div>

      {/* Footer hint */}
      <div className="px-4 py-2.5 border-t border-border">
        <p className="text-xs text-muted-foreground/60">
          CLI equivalent: <code className="text-xs">nomad dev check</code>
        </p>
      </div>
    </div>
  );
}
