import { Pause, Play, RotateCcw, ShieldAlert, StepForward } from 'lucide-react';
import type { WsConnectionState } from '../hooks/useConductorSocket';
import type { ConductorSnapshot } from '../types/conductor';

interface HeaderBarProps {
  snapshot: ConductorSnapshot;
  wsState: WsConnectionState;
  busyAction: string | null;
  onTogglePlayback: () => void;
  onStepTick: () => void;
  onChangeSpeed: (speed: number) => void;
  onToggleCrashBrake: () => void;
  onReset: () => void;
}

export function HeaderBar({
  snapshot,
  wsState,
  busyAction,
  onTogglePlayback,
  onStepTick,
  onChangeSpeed,
  onToggleCrashBrake,
  onReset,
}: HeaderBarProps) {
  const crashBrake = snapshot.policy.crash_brake_active;

  return (
    <header className="top-header">
      <div className="brand-group">
        <div className="brand-mark">
          <div className="brand-cube">CD</div>
          <span className="brand-title">CONDUCTOR</span>
        </div>
        <span className="brand-tagline">
          Your bots may be independent. Their risk isn&apos;t.
        </span>
      </div>

      <div className="header-controls">
        <span className="sim-badge" title="All market ticks, funding rates, and fills are strictly simulated">
          SIMULATED ENGINE — NOT LIVE EXCHANGE DATA
        </span>

        <span className={`ws-badge ${wsState === 'CONNECTED' ? 'connected' : ''}`}>
          <span className="ws-dot" />
          {wsState === 'CONNECTED' ? `WS LIVE · T${snapshot.tick_count}` : wsState}
        </span>

        <button
          type="button"
          className={`btn btn-xs ${snapshot.sim_running ? 'btn-primary' : 'btn-allow'}`}
          onClick={onTogglePlayback}
          disabled={busyAction !== null}
          title={snapshot.sim_running ? 'Pause live market & bot simulation' : 'Resume simulation'}
        >
          {snapshot.sim_running ? <Pause size={12} /> : <Play size={12} />}
          {snapshot.sim_running ? 'PAUSE' : 'PLAY'}
        </button>

        <button
          type="button"
          className="btn btn-xs"
          onClick={onStepTick}
          disabled={busyAction !== null}
          title="Advance simulation by exactly 1 deterministic tick"
        >
          <StepForward size={12} />
          STEP
        </button>

        <select
          className="select"
          style={{ width: 'auto', padding: '3px 6px', fontSize: '10.5px' }}
          value={snapshot.sim_speed}
          onChange={(e) => onChangeSpeed(Number(e.target.value))}
          aria-label="Simulation speed"
        >
          <option value={0.5}>0.5x</option>
          <option value={1}>1x</option>
          <option value={2}>2x</option>
          <option value={4}>4x</option>
        </select>

        <button
          type="button"
          className={`btn btn-xs ${crashBrake ? 'btn-danger' : ''}`}
          onClick={onToggleCrashBrake}
          disabled={busyAction !== null}
          title="Engage or disengage portfolio-wide Crash Brake"
        >
          <ShieldAlert size={12} />
          {crashBrake ? 'CRASH BRAKE: ON' : 'CRASH BRAKE: OFF'}
        </button>

        <button
          type="button"
          className="btn btn-xs"
          onClick={onReset}
          disabled={busyAction !== null}
          title="Reset SQLite persistence and restore baseline simulation state"
        >
          <RotateCcw size={12} />
          RESET
        </button>
      </div>
    </header>
  );
}
