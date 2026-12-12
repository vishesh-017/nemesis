import { useEffect, useState } from 'react';
import { Check, Cpu, Loader2, ShieldCheck, X } from 'lucide-react';
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { Guardrail, RedTeamCandidate, RedTeamConfig, RedTeamResult } from '../types/conductor';
import { fmtUsd } from '../utils/format';

interface RedTeamModuleProps {
  redTeam: RedTeamResult;
  guardrails: Guardrail[];
  highlighted?: boolean;
  focusGovernance?: boolean;
  onRunRedTeam: (config: RedTeamConfig) => Promise<void>;
  onReviewGuardrail: (guardrailId: string, approve: boolean) => Promise<void>;
}

export function RedTeamModule({
  redTeam,
  guardrails,
  highlighted = false,
  focusGovernance = false,
  onRunRedTeam,
  onReviewGuardrail,
}: RedTeamModuleProps) {
  const [popSize, setPopSize] = useState(String(redTeam.config.population_size));
  const [generations, setGenerations] = useState(String(redTeam.config.generations));
  const [mutationRate, setMutationRate] = useState(String(redTeam.config.mutation_rate));
  const [minDepth, setMinDepth] = useState(String(redTeam.config.min_crash_depth_pct));
  const [maxDepth, setMaxDepth] = useState(String(redTeam.config.max_crash_depth_pct));
  const [minSpeed, setMinSpeed] = useState(String(redTeam.config.min_crash_speed_steps));
  const [maxSpeed, setMaxSpeed] = useState(String(redTeam.config.max_crash_speed_steps));
  const [minVol, setMinVol] = useState(String(redTeam.config.min_volatility_pct));
  const [maxVol, setMaxVol] = useState(String(redTeam.config.max_volatility_pct));
  const [minFund, setMinFund] = useState(String(redTeam.config.min_funding_rate_bps));
  const [maxFund, setMaxFund] = useState(String(redTeam.config.max_funding_rate_bps));
  const [minSlip, setMinSlip] = useState(String(redTeam.config.min_slippage_bps));
  const [maxSlip, setMaxSlip] = useState(String(redTeam.config.max_slippage_bps));
  const [seed, setSeed] = useState(String(redTeam.config.seed));
  const [selectedGenView, setSelectedGenView] = useState<'TOP' | number>('TOP');
  const [validationError, setValidationError] = useState<string | null>(null);
  const [reviewingId, setReviewingId] = useState<string | null>(null);

  useEffect(() => {
    setPopSize(String(redTeam.config.population_size));
    setGenerations(String(redTeam.config.generations));
    setMutationRate(String(redTeam.config.mutation_rate));
    setMinDepth(String(redTeam.config.min_crash_depth_pct));
    setMaxDepth(String(redTeam.config.max_crash_depth_pct));
    setMinSpeed(String(redTeam.config.min_crash_speed_steps));
    setMaxSpeed(String(redTeam.config.max_crash_speed_steps));
    setMinVol(String(redTeam.config.min_volatility_pct));
    setMaxVol(String(redTeam.config.max_volatility_pct));
    setMinFund(String(redTeam.config.min_funding_rate_bps));
    setMaxFund(String(redTeam.config.max_funding_rate_bps));
    setMinSlip(String(redTeam.config.min_slippage_bps));
    setMaxSlip(String(redTeam.config.max_slippage_bps));
    setSeed(String(redTeam.config.seed));
  }, [redTeam.run_id]);

  const isRunning = redTeam.status === 'RUNNING';
  const worst = redTeam.worst_case_scenario;

  const handleRun = async () => {
    const dMin = Math.max(5, Math.min(30, Number(minDepth) || 10));
    const dMax = Math.max(15, Math.min(70, Number(maxDepth) || 52));
    const sMin = Math.max(5, Math.min(20, Number(minSpeed) || 6));
    const sMax = Math.max(15, Math.min(80, Number(maxSpeed) || 48));
    const vMin = Math.max(50, Math.min(150, Number(minVol) || 75));
    const vMax = Math.max(120, Math.min(400, Number(maxVol) || 300));
    const fMin = Math.max(-200, Math.min(0, Number(minFund) || -120));
    const fMax = Math.max(0, Math.min(200, Number(maxFund) || 120));
    const slMin = Math.max(2, Math.min(50, Number(minSlip) || 8));
    const slMax = Math.max(30, Math.min(300, Number(maxSlip) || 180));

    if (dMin > dMax || sMin > sMax || vMin > vMax || fMin > fMax || slMin > slMax) {
      setValidationError('All Red Team GA bounds must satisfy Min <= Max.');
      return;
    }
    setValidationError(null);
    setSelectedGenView('TOP');
    await onRunRedTeam({
      population_size: Math.max(8, Math.min(32, Number(popSize) || 16)),
      generations: Math.max(3, Math.min(25, Number(generations) || 10)),
      mutation_rate: Math.max(0.05, Math.min(0.6, Number(mutationRate) || 0.25)),
      min_crash_depth_pct: dMin,
      max_crash_depth_pct: dMax,
      min_crash_speed_steps: sMin,
      max_crash_speed_steps: sMax,
      min_volatility_pct: vMin,
      max_volatility_pct: vMax,
      min_funding_rate_bps: fMin,
      max_funding_rate_bps: fMax,
      min_slippage_bps: slMin,
      max_slippage_bps: slMax,
      seed: Math.max(1, Number(seed) || 101),
    });
  };

  const topFour = redTeam.top_candidates.slice(0, 4);
  const maxLen = Math.max(...topFour.map((c) => c.scenario_path.length), 0);
  const pathChartData = Array.from({ length: maxLen }, (_, idx) => {
    const row: Record<string, number> = { step: idx };
    topFour.forEach((cand, ci) => {
      if (idx < cand.scenario_path.length) {
        row[`cand_${ci}`] = cand.scenario_path[idx];
      }
    });
    return row;
  });

  const genDetailList = redTeam.generations_detail ?? [];
  const displayedCandidates: RedTeamCandidate[] =
    selectedGenView === 'TOP'
      ? redTeam.top_candidates
      : genDetailList.find((g) => g.generation === selectedGenView)?.candidates ??
        redTeam.latest_candidates;

  const pendingGuardrails = guardrails.filter((g) => g.status === 'PENDING_APPROVAL');

  return (
    <section
      className={`panel ${highlighted && !focusGovernance ? 'demo-focus-ring' : ''}`}
      aria-label="Red Team Genetic Algorithm"
    >
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">6. Red Team Evolutionary Search (Genetic Algorithm)</span>
          <span className="panel-subtitle">
            Bounded adversarial search · realism-constrained fitness · crash vs calm guardrail testing
          </span>
        </div>
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
          {pendingGuardrails.length > 0 && (
            <span className="pill pill-pending">
              {pendingGuardrails.length} GUARDRAIL AWAITING APPROVAL
            </span>
          )}
          <span
            className={`pill ${
              isRunning ? 'pill-warn' : redTeam.status === 'COMPLETED' ? 'pill-allow' : ''
            }`}
          >
            {isRunning
              ? `GEN ${redTeam.current_generation} / ${redTeam.total_generations}`
              : redTeam.status}
          </span>
          <button
            type="button"
            className="btn btn-primary"
            disabled={isRunning}
            onClick={handleRun}
          >
            {isRunning ? <Loader2 size={13} className="spin" /> : <Cpu size={13} />}
            {isRunning ? 'EVOLVING...' : 'EVOLVE RED TEAM'}
          </button>
        </div>
      </div>

      <div className="panel-body">
        {validationError && (
          <div className="alert-box critical" style={{ fontSize: '11.5px', color: '#fca5a5' }}>
            {validationError}
          </div>
        )}
        {/* Bounded GA Controls grouped cleanly */}
        <div className="subcard" style={{ gap: '12px' }}>
          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(140px, 1fr))',
              gap: '10px',
            }}
          >
            <div>
              <label className="field-label" htmlFor="rt-pop">Population Size</label>
              <input
                id="rt-pop"
                type="number"
                className="input"
                min={8}
                max={32}
                step={1}
                value={popSize}
                onChange={(e) => setPopSize(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="rt-gens">Generations</label>
              <input
                id="rt-gens"
                type="number"
                className="input"
                min={3}
                max={25}
                step={1}
                value={generations}
                onChange={(e) => setGenerations(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="rt-mut">Mutation Rate</label>
              <input
                id="rt-mut"
                type="number"
                className="input"
                step="any"
                min={0.05}
                max={0.6}
                value={mutationRate}
                onChange={(e) => setMutationRate(e.target.value)}
              />
            </div>
            <div>
              <label className="field-label" htmlFor="rt-seed">GA Seed</label>
              <input
                id="rt-seed"
                type="number"
                className="input"
                step={1}
                value={seed}
                onChange={(e) => setSeed(e.target.value)}
              />
            </div>
          </div>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(195px, 1fr))',
              gap: '10px',
              paddingTop: '8px',
              borderTop: '1px solid var(--border-subtle)',
            }}
          >
            <div>
              <label className="field-label" htmlFor="rt-min-depth">Crash Depth Range (%)</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <input
                  id="rt-min-depth"
                  type="number"
                  className="input"
                  step="any"
                  value={minDepth}
                  onChange={(e) => setMinDepth(e.target.value)}
                  aria-label="Min crash depth"
                />
                <span className="text-muted">to</span>
                <input
                  id="rt-max-depth"
                  type="number"
                  className="input"
                  step="any"
                  value={maxDepth}
                  onChange={(e) => setMaxDepth(e.target.value)}
                  aria-label="Max crash depth"
                />
              </div>
            </div>
            <div>
              <label className="field-label" htmlFor="rt-min-speed">Crash Speed (Steps)</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <input
                  id="rt-min-speed"
                  type="number"
                  className="input"
                  step={1}
                  value={minSpeed}
                  onChange={(e) => setMinSpeed(e.target.value)}
                  aria-label="Min crash speed steps"
                />
                <span className="text-muted">to</span>
                <input
                  id="rt-max-speed"
                  type="number"
                  className="input"
                  step={1}
                  value={maxSpeed}
                  onChange={(e) => setMaxSpeed(e.target.value)}
                  aria-label="Max crash speed steps"
                />
              </div>
            </div>
            <div>
              <label className="field-label" htmlFor="rt-min-vol">Volatility Range (%)</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <input
                  id="rt-min-vol"
                  type="number"
                  className="input"
                  step="any"
                  value={minVol}
                  onChange={(e) => setMinVol(e.target.value)}
                  aria-label="Min volatility"
                />
                <span className="text-muted">to</span>
                <input
                  id="rt-max-vol"
                  type="number"
                  className="input"
                  step="any"
                  value={maxVol}
                  onChange={(e) => setMaxVol(e.target.value)}
                  aria-label="Max volatility"
                />
              </div>
            </div>
            <div>
              <label className="field-label" htmlFor="rt-min-fund">Funding Shock Range (bps)</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <input
                  id="rt-min-fund"
                  type="number"
                  className="input"
                  step="any"
                  value={minFund}
                  onChange={(e) => setMinFund(e.target.value)}
                  aria-label="Min funding shock"
                />
                <span className="text-muted">to</span>
                <input
                  id="rt-max-fund"
                  type="number"
                  className="input"
                  step="any"
                  value={maxFund}
                  onChange={(e) => setMaxFund(e.target.value)}
                  aria-label="Max funding shock"
                />
              </div>
            </div>
            <div>
              <label className="field-label" htmlFor="rt-min-slip">Slippage Shock Range (bps)</label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '5px' }}>
                <input
                  id="rt-min-slip"
                  type="number"
                  className="input"
                  step="any"
                  value={minSlip}
                  onChange={(e) => setMinSlip(e.target.value)}
                  aria-label="Min slippage"
                />
                <span className="text-muted">to</span>
                <input
                  id="rt-max-slip"
                  type="number"
                  className="input"
                  step="any"
                  value={maxSlip}
                  onChange={(e) => setMaxSlip(e.target.value)}
                  aria-label="Max slippage"
                />
              </div>
            </div>
          </div>
        </div>

        {/* Transparent Fitness Function & Realism Constraints */}
        <div
          style={{
            background: '#080a0f',
            border: '1px solid var(--border-subtle)',
            padding: '8px 10px',
            fontSize: '11px',
          }}
        >
          <div className="mono" style={{ color: '#93c5fd', marginBottom: '3px' }}>
            <strong>Fitness Function:</strong>{' '}
            {redTeam.fitness_formula ||
              'Score = (2.2 × MaxDD%) + (0.45 × max(0, PeakMargin% - 35)) + (2.0 × FundingBleed%) + (1.8 × CapBreaches) - RealismPenalty'}
          </div>
          <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
            Realism Constraints:{' '}
            {(
              redTeam.realism_constraints ?? [
                'Vol-to-Crash Floor',
                'Liquidity-to-Vol Floor',
                'Crash Velocity Cap',
              ]
            ).join(' · ')}
          </div>
        </div>

        {/* Human-in-the-Loop Guardrail Governance */}
        <div
          className={focusGovernance ? 'demo-focus-ring' : undefined}
          style={{
            border: '1px solid var(--border-strong)',
            background: '#090b10',
            padding: '10px',
            borderRadius: '2px',
          }}
        >
          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginBottom: '8px',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', gap: '6px', fontWeight: 600 }}>
              <ShieldCheck size={14} className="text-warn" />
              <span>Guardrail Governance (Explicit Human Approval Required Before Activation)</span>
            </div>
            <span className="mono text-muted" style={{ fontSize: '11px' }}>
              {guardrails.filter((g) => g.status === 'ACTIVE').length} Active ·{' '}
              {pendingGuardrails.length} Pending
            </span>
          </div>

          {guardrails.length === 0 ? (
            <div className="text-muted" style={{ fontSize: '11.5px' }}>
              No guardrails proposed yet. Run Red Team GA evolution to discover a worst-case scenario, test a proposed guardrail against both the crash &amp; a calm market, and review before activation.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
              {guardrails.map((g) => (
                <div
                  key={g.guardrail_id}
                  className={`alert-box ${
                    g.status === 'PENDING_APPROVAL'
                      ? 'warn'
                      : g.status === 'ACTIVE'
                        ? 'allow'
                        : ''
                  }`}
                >
                  <div
                    style={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                      gap: '8px',
                      flexWrap: 'wrap',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                      <span
                        className={`pill ${
                          g.status === 'ACTIVE'
                            ? 'pill-allow'
                            : g.status === 'PENDING_APPROVAL'
                              ? 'pill-pending'
                              : 'pill-rejected'
                        }`}
                      >
                        {g.status === 'PENDING_APPROVAL' ? 'AWAITING HUMAN APPROVAL' : g.status}
                      </span>
                      <strong style={{ fontSize: '12px' }}>{g.title}</strong>
                    </div>

                    {g.status === 'PENDING_APPROVAL' ? (
                      <div style={{ display: 'flex', gap: '6px' }}>
                        <button
                          type="button"
                          className="btn btn-xs btn-allow"
                          disabled={reviewingId === g.guardrail_id}
                          onClick={async () => {
                            setReviewingId(g.guardrail_id);
                            try {
                              await onReviewGuardrail(g.guardrail_id, true);
                            } finally {
                              setReviewingId(null);
                            }
                          }}
                        >
                          {reviewingId === g.guardrail_id ? (
                            <Loader2 size={12} className="spin" />
                          ) : (
                            <Check size={12} />
                          )}
                          APPROVE GUARDRAIL
                        </button>
                        <button
                          type="button"
                          className="btn btn-xs btn-danger"
                          disabled={reviewingId === g.guardrail_id}
                          onClick={async () => {
                            setReviewingId(g.guardrail_id);
                            try {
                              await onReviewGuardrail(g.guardrail_id, false);
                            } finally {
                              setReviewingId(null);
                            }
                          }}
                        >
                          <X size={12} />
                          REJECT
                        </button>
                      </div>
                    ) : (
                      <span className="mono text-muted" style={{ fontSize: '10.5px' }}>
                        Reviewed by {g.reviewed_by}
                      </span>
                    )}
                  </div>
                  <div className="text-sec" style={{ fontSize: '11.5px' }}>
                    {g.description}
                  </div>
                  <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                    Rationale: {g.rationale}
                  </div>

                  {g.impact_report && (
                    <div
                      className="grid-2"
                      style={{
                        marginTop: '6px',
                        paddingTop: '6px',
                        borderTop: '1px solid var(--border-subtle)',
                      }}
                    >
                      <div
                        style={{
                          background: 'var(--bg-elevated)',
                          border: '1px solid var(--border-subtle)',
                          padding: '6px 8px',
                        }}
                      >
                        <div className="field-label" style={{ color: '#34d399' }}>
                          Counterfactual Crash Test (Same Scenario)
                        </div>
                        <div className="mono" style={{ fontSize: '11px' }}>
                          Drawdown: <strong>{g.impact_report.baseline_crash_drawdown_pct.toFixed(2)}%</strong> →{' '}
                          <strong className="text-pos">
                            {g.impact_report.guarded_crash_drawdown_pct.toFixed(2)}%
                          </strong>{' '}
                          (Improvement:{' '}
                          <strong
                            className={
                              g.impact_report.drawdown_improvement_pct >= 0 ? 'text-pos' : 'text-neg'
                            }
                          >
                            {g.impact_report.drawdown_improvement_pct >= 0 ? '+' : ''}
                            {g.impact_report.drawdown_improvement_pct.toFixed(2)}%
                          </strong>
                          )
                        </div>
                        <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                          Equity: {fmtUsd(g.impact_report.baseline_crash_ending_equity_usd, false, 2)} →{' '}
                          {fmtUsd(g.impact_report.guarded_crash_ending_equity_usd, false, 2)} (
                          {fmtUsd(g.impact_report.crash_capital_saved_usd, true, 2)})
                        </div>
                      </div>

                      <div
                        style={{
                          background: 'var(--bg-elevated)',
                          border: '1px solid var(--border-subtle)',
                          padding: '6px 8px',
                        }}
                      >
                        <div className="field-label" style={{ color: '#fbbf24' }}>
                          Separate Calm-Market Test (Opportunity Cost)
                        </div>
                        <div className="mono" style={{ fontSize: '11px' }}>
                          Calm P&amp;L: {fmtUsd(g.impact_report.baseline_calm_net_pnl_usd, true, 2)} →{' '}
                          {fmtUsd(g.impact_report.guarded_calm_net_pnl_usd, true, 2)}
                        </div>
                        <div className="mono text-muted" style={{ fontSize: '10.5px' }}>
                          Opportunity Cost:{' '}
                          <strong
                            className={
                              g.impact_report.calm_opportunity_cost_usd > 0 ? 'text-warn' : 'text-pos'
                            }
                          >
                            {fmtUsd(g.impact_report.calm_opportunity_cost_usd, true, 2)} (
                            {g.impact_report.calm_opportunity_cost_pct.toFixed(3)}%)
                          </strong>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Worst-case Summary & Charts */}
        {redTeam.generation_history.length > 0 && (
          <>
            {worst && (
              <div className="kpi-grid">
                <div className="kpi-box">
                  <div className="kpi-box-label">Worst-Case Score</div>
                  <div className="kpi-box-val text-neg">{worst.worst_case_score.toFixed(2)}</div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Adversarial Crash</div>
                  <div className="kpi-box-val text-neg">
                    -{worst.crash_depth_pct.toFixed(1)}% / {worst.crash_speed_steps} steps
                  </div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Vol / Funding / Slip</div>
                  <div className="kpi-box-val text-warn" style={{ fontSize: '12px' }}>
                    {worst.volatility_pct.toFixed(0)}% · {worst.funding_rate_bps >= 0 ? '+' : ''}
                    {worst.funding_rate_bps.toFixed(0)}bp · {worst.slippage_bps.toFixed(0)}bp
                  </div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Protected Drawdown</div>
                  <div className="kpi-box-val text-warn">{worst.protected_drawdown_pct.toFixed(2)}%</div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Fitness Breakdown</div>
                  <div className="kpi-box-val" style={{ fontSize: '11px' }}>
                    {worst.fitness_breakdown
                      ? `DD ${worst.fitness_breakdown.drawdown_component} + Mgn ${worst.fitness_breakdown.margin_strain_component} + Fund ${worst.fitness_breakdown.funding_bleed_component} - Pen ${worst.fitness_breakdown.realism_penalty}`
                      : `Margin ${worst.peak_margin_util_pct.toFixed(1)}%`}
                  </div>
                </div>
              </div>
            )}

            <div className="grid-2">
              <div style={{ height: '240px', minWidth: 0 }}>
                <div className="field-label">
                  GA Evolution Convergence (Best &amp; Mean Worst-Case Score per Generation)
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={redTeam.generation_history} margin={{ top: 6, right: 10, left: 6, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="generation"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `G${v}`}
                    />
                    <YAxis
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      width={48}
                      label={{
                        value: 'Score / DD%',
                        angle: -90,
                        position: 'insideLeft',
                        fill: '#7e8fa8',
                        fontSize: 9.5,
                      }}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
                      labelFormatter={(gVal) => `Generation G${gVal}`}
                    />
                    <Legend wrapperStyle={{ fontSize: '11px' }} />
                    <Line
                      type="monotone"
                      dataKey="best_score"
                      name="Worst-Case Score (Best)"
                      stroke="#ef4444"
                      strokeWidth={2}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="mean_score"
                      name="Generation Mean Score"
                      stroke="#f59e0b"
                      strokeWidth={1.6}
                      isAnimationActive={false}
                    />
                    <Line
                      type="monotone"
                      dataKey="worst_drawdown_pct"
                      name="Max Protected DD %"
                      stroke="#60a5fa"
                      strokeDasharray="4 2"
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>

              <div style={{ height: '240px', minWidth: 0 }}>
                <div className="field-label">
                  Top Evolved Stress Scenario Equity Paths (Current Fleet)
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={pathChartData} margin={{ top: 6, right: 10, left: 8, bottom: 4 }}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="step"
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `S${v}`}
                    />
                    <YAxis
                      stroke="#7e8fa8"
                      fontSize={10.5}
                      width={56}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                      label={{
                        value: 'Equity ($)',
                        angle: -90,
                        position: 'insideLeft',
                        fill: '#7e8fa8',
                        fontSize: 9.5,
                      }}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
                      labelFormatter={(sVal) => `Scenario Step S${sVal}`}
                      formatter={(val: number) => fmtUsd(val, false, 2)}
                    />
                    <Legend wrapperStyle={{ fontSize: '10.5px' }} />
                    {topFour.map((c, idx) => {
                      const colors = ['#ef4444', '#f59e0b', '#fb7185', '#60a5fa'];
                      return (
                        <Line
                          key={c.candidate_id}
                          type="monotone"
                          dataKey={`cand_${idx}`}
                          name={`#${idx + 1} (${c.worst_case_score.toFixed(1)} · -${c.crash_depth_pct.toFixed(0)}%)`}
                          stroke={colors[idx % colors.length]}
                          strokeWidth={idx === 0 ? 2.2 : 1.4}
                          dot={false}
                          isAnimationActive={false}
                        />
                      );
                    })}
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            {/* Generation-by-Generation Candidate Browser */}
            <div>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  flexWrap: 'wrap',
                  gap: '6px',
                  marginBottom: '6px',
                }}
              >
                <span className="field-label" style={{ marginBottom: 0 }}>
                  Candidate Scenarios &amp; Scores by Generation
                </span>
                <div style={{ display: 'flex', gap: '4px', flexWrap: 'wrap' }}>
                  <button
                    type="button"
                    className={`btn btn-xs ${selectedGenView === 'TOP' ? 'btn-primary' : ''}`}
                    onClick={() => setSelectedGenView('TOP')}
                  >
                    TOP OVERALL
                  </button>
                  {redTeam.generation_history.map((gh) => (
                    <button
                      key={gh.generation}
                      type="button"
                      className={`btn btn-xs ${selectedGenView === gh.generation ? 'btn-primary' : ''}`}
                      onClick={() => setSelectedGenView(gh.generation)}
                    >
                      G{gh.generation} ({gh.best_score.toFixed(1)})
                    </button>
                  ))}
                </div>
              </div>

              <div className="table-wrap" style={{ maxHeight: '240px', overflowY: 'auto' }}>
                <table className="term-table">
                  <thead>
                    <tr>
                      <th>Candidate</th>
                      <th>Gen</th>
                      <th className="num-right">Depth</th>
                      <th className="num-right">Speed</th>
                      <th className="num-right">Vol</th>
                      <th className="num-right">Funding</th>
                      <th className="num-right">Slip</th>
                      <th className="num-right">DD %</th>
                      <th className="num-right">Penalty</th>
                      <th className="num-right">Score</th>
                    </tr>
                  </thead>
                  <tbody>
                    {displayedCandidates.map((c) => (
                      <tr key={c.candidate_id}>
                        <td className="mono">{c.candidate_id}</td>
                        <td className="mono">G{c.generation}</td>
                        <td className="num-right text-neg">-{c.crash_depth_pct.toFixed(1)}%</td>
                        <td className="num-right">{c.crash_speed_steps}</td>
                        <td className="num-right">{c.volatility_pct.toFixed(0)}%</td>
                        <td className="num-right">{c.funding_rate_bps.toFixed(1)}</td>
                        <td className="num-right">{c.slippage_bps.toFixed(1)}</td>
                        <td className="num-right text-warn">{c.protected_drawdown_pct.toFixed(2)}%</td>
                        <td className="num-right text-muted">
                          -{c.fitness_breakdown?.realism_penalty.toFixed(1) ?? '0.0'}
                        </td>
                        <td className="num-right">
                          <span className="pill pill-block">{c.worst_case_score.toFixed(2)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
