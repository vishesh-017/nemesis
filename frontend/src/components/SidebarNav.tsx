import {
  Activity,
  CheckCircle2,
  Clock,
  Compass,
  Cpu,
  Flame,
  Layers,
  Loader2,
  Minus,
  Pause,
  Play,
  Plus,
  RotateCcw,
  ScrollText,
  ShieldAlert,
  ShieldCheck,
  StepForward,
  X,
} from 'lucide-react';
import type { WsConnectionState } from '../hooks/useConductorSocket';
import type { ConductorSnapshot } from '../types/conductor';
import { fmtCountdown } from '../utils/format';
import { DEMO_STEPS } from './GuidedDemoBar';

export type TerminalTab =
  | 'FLEET'
  | 'COLLISION'
  | 'ARBITRATION'
  | 'FUNDING'
  | 'BLACK_SWAN'
  | 'RED_TEAM'
  | 'AUDIT_LOG';

interface SidebarNavProps {
  snapshot: ConductorSnapshot;
  wsState: WsConnectionState;
  activeTab: TerminalTab;
  busyAction: string | null;
  demoActive: boolean;
  demoStep: number;
  mobileOpen: boolean;
  onCloseMobile: () => void;
  onSelectTab: (tab: TerminalTab) => void;
  onStartOrResetDemo: () => void;
  onSelectDemoStep: (step: number, execute: boolean) => void;
  onExitDemo: () => void;
  onTogglePlayback: () => void;
  onStepTick: () => void;
  onChangeSpeed: (speed: number) => void;
  onToggleCrashBrake: () => void;
  onReset: () => void;
  onSwitchMarketFeed: (mode: 'SIMULATED' | 'LIVE_DELTA') => void;
}

const SPEED_LADDER = [0.25, 0.5, 1, 2, 4, 8];

export function SidebarNav({
  snapshot,
  wsState,
  activeTab,
  busyAction,
  demoActive,
  demoStep,
  mobileOpen,
  onCloseMobile,
  onSelectTab,
  onStartOrResetDemo,
  onSelectDemoStep,
  onExitDemo,
  onTogglePlayback,
  onStepTick,
  onChangeSpeed,
  onToggleCrashBrake,
  onReset,
  onSwitchMarketFeed,
}: SidebarNavProps) {
  const isLiveDelta = snapshot.market_data_mode === 'LIVE_DELTA';
  const warningCount = snapshot.collision.warnings.length;
  const pendingGuardrails = snapshot.guardrails.filter(
    (g) => g.status === 'PENDING_APPROVAL'
  ).length;
  const activeGuardrails = snapshot.guardrails.filter((g) => g.status === 'ACTIVE').length;
  const completedSet = new Set(snapshot.demo?.completed_steps ?? []);
  const crashBrake = snapshot.policy.crash_brake_active;
  const simClockStr = fmtCountdown(snapshot.sim_elapsed_sec);
  const isBusyOrStreaming =
    busyAction !== null ||
    snapshot.black_swan.status === 'RUNNING' ||
    snapshot.red_team.status === 'RUNNING';

  const stepSpeed = (delta: -1 | 1) => {
    const currIdx = SPEED_LADDER.findIndex((s) => Math.abs(s - snapshot.sim_speed) < 0.01);
    const idx = currIdx >= 0 ? currIdx : 2;
    const nextIdx = Math.max(0, Math.min(SPEED_LADDER.length - 1, idx + delta));
    onChangeSpeed(SPEED_LADDER[nextIdx]);
  };

  const handleNavClick = (tab: TerminalTab) => {
    onSelectTab(tab);
    onCloseMobile();
  };

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`sidebar ${mobileOpen ? 'open' : ''}`}
        aria-label="NEMESIS Primary Navigation Sidebar"
      >
        {/* Brand Block */}
        <div className="sidebar-brand">
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', width: '100%' }}>
            <div className="brand-mark">
              <div className="brand-cube">NM</div>
              <div>
                <div className="brand-title">NEMESIS</div>
                <div style={{ fontSize: '10.5px', color: 'var(--text-muted)' }}>
                  Risk Control Tower
                </div>
              </div>
            </div>
            <button
              type="button"
              className="btn btn-xs sidebar-mobile-close"
              onClick={onCloseMobile}
              aria-label="Close sidebar"
            >
              <X size={13} />
            </button>
          </div>

          <div className="sim-badge" style={{ width: '100%', justifyContent: 'center' }}>
            <span className="sim-pulse-dot" />
            {isLiveDelta ? 'LIVE DELTA EXCHANGE' : 'SYNTHETIC MARKET FEED'}
          </div>
          <div className="mono text-muted" style={{ fontSize: '10px', textAlign: 'center', width: '100%' }}>
            {isLiveDelta
              ? 'Delta Exchange BTCUSD / ETHUSD'
              : 'Local Synthetic Feed · SQLite Ledger'}
          </div>

          <div
            className="toolbar-group"
            style={{ width: '100%', justifyContent: 'space-between', marginTop: '2px' }}
            role="group"
            aria-label="Market data feed selector"
          >
            <button
              type="button"
              className={`btn btn-xs ${!isLiveDelta ? 'btn-primary' : ''}`}
              style={{ flex: 1, border: 'none' }}
              disabled={busyAction !== null || !isLiveDelta}
              onClick={() => onSwitchMarketFeed('SIMULATED')}
              title="Use local synthetic correlated market feed"
            >
              SYNTHETIC
            </button>
            <button
              type="button"
              className={`btn btn-xs ${isLiveDelta ? 'btn-allow' : ''}`}
              style={{ flex: 1, border: 'none' }}
              disabled={busyAction !== null || isLiveDelta}
              onClick={() => onSwitchMarketFeed('LIVE_DELTA')}
              title="Stream live BTCUSD/ETHUSD marks & funding from Delta Exchange"
            >
              {busyAction === 'market_feed' ? (
                <Loader2 size={11} className="spin" />
              ) : null}
              LIVE DELTA
            </button>
          </div>
        </div>

        {/* Navigation Sections */}
        <nav className="sidebar-scroll" aria-label="Control Tower Sections">
          <div className="sidebar-group">
            <div className="sidebar-section-label">Portfolio &amp; Risk</div>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'FLEET' ? 'active' : ''}`}
              onClick={() => handleNavClick('FLEET')}
            >
              <span className="sidebar-link-main">
                <Activity size={14} />
                <span>Fleet Monitor</span>
              </span>
              <span className="tab-count">
                {snapshot.bots.filter((b) => b.status === 'ACTIVE').length}/{snapshot.bots.length}
              </span>
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'COLLISION' ? 'active' : ''}`}
              onClick={() => handleNavClick('COLLISION')}
            >
              <span className="sidebar-link-main">
                <Layers size={14} />
                <span>Collision Engine</span>
              </span>
              {warningCount > 0 ? (
                <span className={`tab-count ${warningCount > 1 ? 'risk' : 'warn'}`}>
                  {warningCount}
                </span>
              ) : (
                <span className="tab-count" style={{ color: '#34d399' }}>SAFE</span>
              )}
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'ARBITRATION' ? 'active' : ''}`}
              onClick={() => handleNavClick('ARBITRATION')}
            >
              <span className="sidebar-link-main">
                <ShieldCheck size={14} />
                <span>Signal Arbitration</span>
              </span>
              {snapshot.delayed_queue.length > 0 ? (
                <span className="tab-count warn">{snapshot.delayed_queue.length} DLY</span>
              ) : (
                <span className="tab-count">{snapshot.recent_decisions.length}</span>
              )}
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'FUNDING' ? 'active' : ''}`}
              onClick={() => handleNavClick('FUNDING')}
            >
              <span className="sidebar-link-main">
                <Clock size={14} />
                <span>Funding Clock</span>
              </span>
              <span className="tab-count mono">{fmtCountdown(snapshot.funding.countdown_seconds)}</span>
            </button>
          </div>

          <div className="sidebar-group">
            <div className="sidebar-section-label">Stress &amp; Governance</div>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'BLACK_SWAN' ? 'active' : ''}`}
              onClick={() => handleNavClick('BLACK_SWAN')}
            >
              <span className="sidebar-link-main">
                <Flame size={14} />
                <span>Black Swan Engine</span>
              </span>
              {snapshot.black_swan.status === 'RUNNING' ? (
                <span className="tab-count risk">LIVE</span>
              ) : snapshot.black_swan.status === 'COMPLETED' ? (
                <span className="tab-count" style={{ color: '#34d399' }}>DONE</span>
              ) : null}
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'RED_TEAM' ? 'active' : ''}`}
              onClick={() => handleNavClick('RED_TEAM')}
            >
              <span className="sidebar-link-main">
                <Cpu size={14} />
                <span>Red Team GA</span>
              </span>
              {pendingGuardrails > 0 ? (
                <span className="tab-count warn">{pendingGuardrails} PEND</span>
              ) : activeGuardrails > 0 ? (
                <span className="tab-count" style={{ color: '#34d399' }}>{activeGuardrails} ACT</span>
              ) : null}
            </button>

            <button
              type="button"
              className={`sidebar-link ${activeTab === 'AUDIT_LOG' ? 'active' : ''}`}
              onClick={() => handleNavClick('AUDIT_LOG')}
            >
              <span className="sidebar-link-main">
                <ScrollText size={14} />
                <span>Summary &amp; Audit</span>
              </span>
              <span className="tab-count">{snapshot.audit_logs.length}</span>
            </button>
          </div>

          {/* Guided Walkthrough Sequence Section */}
          <div className="sidebar-group">
            <div className="sidebar-section-label" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <span>Guided Walkthrough</span>
              {demoActive && <span className="text-warn">{demoStep}/10</span>}
            </div>

            <div style={{ display: 'flex', gap: '6px' }}>
              <button
                type="button"
                className={`btn btn-xs ${demoActive ? 'btn-primary' : 'btn-allow'}`}
                style={{ flex: 1 }}
                onClick={() => {
                  onStartOrResetDemo();
                  onCloseMobile();
                }}
                disabled={busyAction !== null}
              >
                {busyAction === 'demo_reset' ? (
                  <Loader2 size={12} className="spin" />
                ) : (
                  <Compass size={12} />
                )}
                {demoActive ? 'RESTART TOUR' : 'START TOUR'}
              </button>
              {demoActive && (
                <button
                  type="button"
                  className="btn btn-xs"
                  onClick={onExitDemo}
                  disabled={busyAction !== null}
                  title="Close guided walkthrough (keeps current portfolio state)"
                >
                  FREE
                </button>
              )}
            </div>

            {demoActive && (
              <div className="sidebar-demo-list" role="tablist" aria-label="10-Step Walkthrough Navigation">
                {DEMO_STEPS.map((s) => {
                  const isCurrent = s.step === demoStep;
                  const isDone = completedSet.has(s.step);
                  const lockedNine = s.step === 9 && activeGuardrails === 0;
                  return (
                    <button
                      key={s.step}
                      type="button"
                      role="tab"
                      aria-selected={isCurrent}
                      disabled={isBusyOrStreaming || lockedNine}
                      className={`sidebar-demo-item ${isCurrent ? 'current' : ''} ${isDone ? 'done' : ''}`}
                      onClick={() => {
                        onSelectDemoStep(s.step, s.step !== 1);
                        onCloseMobile();
                      }}
                      title={lockedNine ? 'Approve a guardrail in Step 8 first' : s.title}
                    >
                      <span className="sidebar-demo-num">
                        {isDone && !isCurrent ? (
                          <CheckCircle2 size={11} />
                        ) : (
                          String(s.step).padStart(2, '0')
                        )}
                      </span>
                      <span className="sidebar-demo-label">{s.shortTitle}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </nav>

        {/* Bottom Simulation Engine Dock */}
        <div className="sidebar-footer">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span className={`ws-badge ${wsState === 'CONNECTED' ? 'connected' : ''}`} style={{ width: '100%', justifyContent: 'space-between' }}>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                <span className="ws-dot" />
                {wsState === 'CONNECTED' ? 'ENGINE SYNC' : wsState}
              </span>
              <span>{simClockStr} · T{snapshot.tick_count}</span>
            </span>
          </div>

          <div className="sidebar-clock-row">
            <button
              type="button"
              className={`btn btn-xs ${snapshot.sim_running ? 'btn-primary' : 'btn-allow'}`}
              style={{ flex: 1 }}
              onClick={onTogglePlayback}
              disabled={busyAction !== null}
            >
              {busyAction === 'playback' ? (
                <Loader2 size={11} className="spin" />
              ) : snapshot.sim_running ? (
                <Pause size={11} />
              ) : (
                <Play size={11} />
              )}
              {snapshot.sim_running ? 'PAUSE' : 'RESUME'}
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={onStepTick}
              disabled={busyAction !== null}
              title="Advance +1 engine tick"
            >
              <StepForward size={11} />
              +1
            </button>
          </div>

          <div className="sidebar-clock-row">
            <div className="toolbar-group" style={{ flex: 1, justifyContent: 'space-between' }}>
              <button
                type="button"
                className="btn btn-xs"
                style={{ border: 'none' }}
                disabled={busyAction !== null || snapshot.sim_speed <= SPEED_LADDER[0]}
                onClick={() => stepSpeed(-1)}
                aria-label="Slow down clock"
              >
                <Minus size={11} />
              </button>
              <span className="mono" style={{ fontSize: '11px', fontWeight: 600 }}>
                {snapshot.sim_speed}x speed
              </span>
              <button
                type="button"
                className="btn btn-xs"
                style={{ border: 'none' }}
                disabled={busyAction !== null || snapshot.sim_speed >= SPEED_LADDER[SPEED_LADDER.length - 1]}
                onClick={() => stepSpeed(1)}
                aria-label="Speed up clock"
              >
                <Plus size={11} />
              </button>
            </div>
          </div>

          <div className="sidebar-clock-row">
            <button
              type="button"
              className={`btn btn-xs ${crashBrake ? 'btn-danger' : ''}`}
              style={{ flex: 1 }}
              onClick={onToggleCrashBrake}
              disabled={busyAction !== null}
            >
              <ShieldAlert size={11} />
              {crashBrake ? 'BRAKE ON' : 'BRAKE OFF'}
            </button>
            <button
              type="button"
              className="btn btn-xs"
              onClick={onReset}
              disabled={busyAction !== null}
              title="Reset database & baseline portfolio"
            >
              {busyAction === 'reset' ? <Loader2 size={11} className="spin" /> : <RotateCcw size={11} />}
              RESET DB
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
