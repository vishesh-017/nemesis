import { Compass, Loader2, Menu, RotateCcw } from 'lucide-react';
import type { WsConnectionState } from '../hooks/useConductorSocket';
import type { ConductorSnapshot } from '../types/conductor';
import type { TerminalTab } from './SidebarNav';

interface HeaderBarProps {
  snapshot: ConductorSnapshot;
  wsState: WsConnectionState;
  activeTab: TerminalTab;
  busyAction: string | null;
  demoActive: boolean;
  demoStep: number;
  onOpenSidebar: () => void;
  onStartOrResetDemo: () => void;
  onSwitchMarketFeed: (mode: 'SIMULATED' | 'LIVE_DELTA') => void;
}

const TAB_META: Record<TerminalTab, { title: string; subtitle: string }> = {
  FLEET: {
    title: 'Fleet Monitor & Portfolio Telemetry',
    subtitle: 'Four independent algorithmic bots, position limits, and live mark telemetry',
  },
  COLLISION: {
    title: 'Portfolio Collision Engine',
    subtitle: 'Cross-asset exposure aggregation, network links, manual blind spots, and configurable caps',
  },
  ARBITRATION: {
    title: 'Signal Arbitration & Event Stream',
    subtitle: 'Deterministic 8-rule gate (ALLOW / REDUCE / DELAY / BLOCK) and real-time decision feed',
  },
  FUNDING: {
    title: 'Funding Clock & Cost Model',
    subtitle: '8-hour funding schedule, projected cash transfers, fees & dynamic book slippage',
  },
  BLACK_SWAN: {
    title: 'Black Swan Stress Engine',
    subtitle: 'Identical shock path: Portfolio A (Uncoordinated) vs Portfolio B (NEMESIS)',
  },
  RED_TEAM: {
    title: 'Red Team & Guardrail Governance',
    subtitle: 'Evolutionary stress discovery with counterfactual testing & explicit human approval',
  },
  AUDIT_LOG: {
    title: 'Final Comparison & Persistent Audit Log',
    subtitle: '3-way strategy performance comparison backed by persistent SQLite audit trail',
  },
};

export function HeaderBar({
  snapshot,
  wsState,
  activeTab,
  busyAction,
  demoActive,
  demoStep,
  onOpenSidebar,
  onStartOrResetDemo,
  onSwitchMarketFeed,
}: HeaderBarProps) {
  const meta = TAB_META[activeTab];
  const isLiveDelta = snapshot.market_data_mode === 'LIVE_DELTA';

  return (
    <header className="top-header">
      <div style={{ display: 'flex', alignItems: 'center', gap: '12px', minWidth: 0 }}>
        <button
          type="button"
          className="btn btn-xs sidebar-mobile-toggle"
          onClick={onOpenSidebar}
          aria-label="Open navigation sidebar"
        >
          <Menu size={14} />
        </button>

        <div style={{ minWidth: 0 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', flexWrap: 'wrap' }}>
            <h1 className="page-title">{meta.title}</h1>
            <span className="pill">
              Your bots may be independent. Their risk isn&apos;t.
            </span>
          </div>
          <div className="text-muted" style={{ fontSize: '12px' }}>
            {meta.subtitle}
          </div>
        </div>
      </div>

      <div className="header-controls">
        <button
          type="button"
          className="sim-badge"
          style={{
            cursor: busyAction !== null ? 'not-allowed' : 'pointer',
            borderColor: isLiveDelta ? 'var(--accent-allow-border)' : undefined,
            background: isLiveDelta ? 'var(--accent-allow-bg)' : undefined,
            color: isLiveDelta ? '#6ee7b7' : undefined,
          }}
          disabled={busyAction !== null}
          onClick={() => onSwitchMarketFeed(isLiveDelta ? 'SIMULATED' : 'LIVE_DELTA')}
          title="Switch between Live Delta Exchange market feed and Synthetic market feed"
        >
          <span
            className="sim-pulse-dot"
            style={isLiveDelta ? { background: '#10b981' } : undefined}
          />
          {isLiveDelta
            ? 'LIVE DELTA EXCHANGE'
            : 'SYNTHETIC FEED · GO LIVE'}
        </button>

        <span
          className={`ws-badge ${wsState === 'CONNECTED' ? 'connected' : ''}`}
          title={`Engine Clock ISO: ${snapshot.sim_clock_iso}`}
        >
          <span className="ws-dot" />
          {wsState === 'CONNECTED' ? `T${snapshot.tick_count}` : wsState}
        </span>

        <button
          type="button"
          className={`btn btn-xs ${demoActive ? 'btn-primary' : 'btn-allow'}`}
          onClick={onStartOrResetDemo}
          disabled={busyAction !== null}
          title={
            demoActive
              ? 'Restart Guided Walkthrough at Step 1 (4 individually safe bots)'
              : 'Launch 10-step Guided Product Walkthrough'
          }
        >
          {busyAction === 'demo_reset' ? (
            <Loader2 size={12} className="spin" />
          ) : demoActive ? (
            <RotateCcw size={12} />
          ) : (
            <Compass size={12} />
          )}
          {demoActive ? `TOUR ${demoStep}/10 · RESTART` : 'GUIDED TOUR'}
        </button>
      </div>
    </header>
  );
}
