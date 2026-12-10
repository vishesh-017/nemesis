import { useEffect, useState } from 'react';
import { RefreshCw, Search } from 'lucide-react';
import { apiRequest } from '../hooks/useConductorSocket';
import type { AuditLogEntry } from '../types/conductor';

interface AuditLogProps {
  liveLogs: AuditLogEntry[];
}

export function AuditLog({ liveLogs }: AuditLogProps) {
  const [category, setCategory] = useState('ALL');
  const [severity, setSeverity] = useState('ALL');
  const [asset, setAsset] = useState('ALL');
  const [search, setSearch] = useState('');
  const [filteredLogs, setFilteredLogs] = useState<AuditLogEntry[]>(liveLogs);
  const [selectedLog, setSelectedLog] = useState<AuditLogEntry | null>(null);
  const [loading, setLoading] = useState(false);

  const hasFilters =
    category !== 'ALL' || severity !== 'ALL' || asset !== 'ALL' || search.trim() !== '';

  const fetchFiltered = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ limit: '250' });
      if (category !== 'ALL') params.set('category', category);
      if (severity !== 'ALL') params.set('severity', severity);
      if (asset !== 'ALL') params.set('asset', asset);
      if (search.trim()) params.set('search', search.trim());
      const rows = await apiRequest<AuditLogEntry[]>(`/api/audit-logs?${params.toString()}`);
      setFilteredLogs(rows);
    } finally {
      setLoading(false);
    }
  };

  const latestLogId = liveLogs[0]?.log_id ?? 0;

  // Clear stale selection if reset wiped or replaced the log history
  useEffect(() => {
    if (selectedLog && !liveLogs.some((l) => l.log_id === selectedLog.log_id)) {
      setSelectedLog(null);
    }
  }, [liveLogs, selectedLog]);

  useEffect(() => {
    if (!hasFilters) {
      setFilteredLogs(liveLogs);
      return;
    }
    const timer = window.setTimeout(() => {
      void fetchFiltered();
    }, 150);
    return () => window.clearTimeout(timer);
  }, [hasFilters, latestLogId, category, severity, asset, search]);

  const categories = [
    'ALL',
    'SIGNAL_RECEIVED',
    'ARBITRATION_ALLOW',
    'ARBITRATION_REDUCE',
    'ARBITRATION_DELAY',
    'ARBITRATION_BLOCK',
    'SIMULATED_FILL',
    'RISK_WARNING',
    'BOT_CONFIG_UPDATE',
    'POSITION_MANUAL_UPDATE',
    'FUNDING_SETTLEMENT',
    'CRASH_BRAKE_TRIGGERED',
    'BLACK_SWAN_COMPLETED',
    'RED_TEAM_RUN',
    'GUARDRAIL_PROPOSED',
    'GUARDRAIL_APPROVED',
    'GUARDRAIL_REJECTED',
    'SYSTEM_RESET',
  ];

  return (
    <section className="panel" aria-label="Audit Log">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">7. Persistent Audit Log (SQLite)</span>
          <span className="panel-subtitle">
            Every signal, arbitration decision, simulated fill, risk event, guardrail &amp; approval
          </span>
        </div>
        <span className="pill">{filteredLogs.length} RECORDS</span>
      </div>

      <div className="panel-body">
        {/* Filter Controls */}
        <div
          style={{
            display: 'grid',
            gridTemplateColumns: '1.3fr 0.9fr 0.9fr 1.6fr auto',
            gap: '8px',
            alignItems: 'end',
          }}
        >
          <div>
            <label className="field-label" htmlFor="audit-category">Event Category</label>
            <select
              id="audit-category"
              className="select"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              {categories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="field-label" htmlFor="audit-severity">Severity</label>
            <select
              id="audit-severity"
              className="select"
              value={severity}
              onChange={(e) => setSeverity(e.target.value)}
            >
              <option value="ALL">ALL</option>
              <option value="INFO">INFO</option>
              <option value="WARN">WARN</option>
              <option value="CRITICAL">CRITICAL</option>
            </select>
          </div>
          <div>
            <label className="field-label" htmlFor="audit-asset">Asset</label>
            <select
              id="audit-asset"
              className="select"
              value={asset}
              onChange={(e) => setAsset(e.target.value)}
            >
              <option value="ALL">ALL</option>
              <option value="BTC-PERP">BTC-PERP</option>
              <option value="ETH-PERP">ETH-PERP</option>
              <option value="PORTFOLIO">PORTFOLIO</option>
            </select>
          </div>
          <div>
            <label className="field-label" htmlFor="audit-search">Search Summary / Reason / Source</label>
            <div style={{ position: 'relative' }}>
              <input
                id="audit-search"
                className="input"
                placeholder="Filter text..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
          </div>
          <button
            type="button"
            className="btn"
            disabled={loading}
            onClick={fetchFiltered}
          >
            {loading ? <RefreshCw size={12} /> : <Search size={12} />}
            QUERY DB
          </button>
        </div>

        <div className="grid-asymmetric">
          <div className="table-wrap" style={{ maxHeight: '460px', overflowY: 'auto' }}>
            <table className="term-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Timestamp (UTC)</th>
                  <th>Category</th>
                  <th>Sev</th>
                  <th>Source</th>
                  <th>Asset</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {filteredLogs.map((log) => {
                  const isSel = selectedLog?.log_id === log.log_id;
                  return (
                    <tr
                      key={log.log_id}
                      className={isSel ? 'selected-row' : undefined}
                      style={{ cursor: 'pointer' }}
                      onClick={() => setSelectedLog(log)}
                    >
                      <td className="mono text-muted">#{log.log_id}</td>
                      <td className="mono text-muted" style={{ fontSize: '10.5px', whiteSpace: 'nowrap' }}>
                        {log.iso_time.slice(11, 23)}
                      </td>
                      <td className="mono" style={{ fontSize: '10.5px' }}>
                        {log.category}
                      </td>
                      <td>
                        <span
                          className={`pill ${
                            log.severity === 'CRITICAL'
                              ? 'pill-critical'
                              : log.severity === 'WARN'
                                ? 'pill-warn'
                                : 'pill-info'
                          }`}
                        >
                          {log.severity}
                        </span>
                      </td>
                      <td style={{ fontSize: '11.5px' }}>{log.source}</td>
                      <td className="mono" style={{ fontSize: '11px' }}>
                        {log.asset}
                      </td>
                      <td style={{ fontSize: '11.5px' }}>{log.summary}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div
            style={{
              background: '#090b10',
              border: '1px solid var(--border-strong)',
              padding: '10px',
              borderRadius: '2px',
            }}
          >
            <div className="field-label" style={{ marginBottom: '6px' }}>
              Audit Record Inspector
            </div>
            {!selectedLog ? (
              <div className="text-muted" style={{ fontSize: '12px' }}>
                Select any audit log row to inspect full reason, timestamps, and structured metadata.
              </div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span className="mono" style={{ fontWeight: 600 }}>
                    #{selectedLog.log_id} · {selectedLog.category}
                  </span>
                  <span
                    className={`pill ${
                      selectedLog.severity === 'CRITICAL'
                        ? 'pill-critical'
                        : selectedLog.severity === 'WARN'
                          ? 'pill-warn'
                          : 'pill-info'
                    }`}
                  >
                    {selectedLog.severity}
                  </span>
                </div>
                <div className="mono text-muted" style={{ fontSize: '11px' }}>
                  {selectedLog.iso_time} · Source: {selectedLog.source} · Asset: {selectedLog.asset}
                </div>
                <div style={{ fontWeight: 600, fontSize: '12.5px' }}>{selectedLog.summary}</div>
                <div
                  className="text-sec"
                  style={{
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-subtle)',
                    padding: '8px',
                    fontSize: '11.5px',
                  }}
                >
                  {selectedLog.reason}
                </div>
                <div>
                  <div className="field-label">Structured Payload</div>
                  <pre
                    className="mono"
                    style={{
                      margin: 0,
                      padding: '8px',
                      background: 'var(--bg-void)',
                      border: '1px solid var(--border-subtle)',
                      fontSize: '10.5px',
                      overflowX: 'auto',
                      color: '#93c5fd',
                    }}
                  >
                    {JSON.stringify(selectedLog.metadata, null, 2)}
                  </pre>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
