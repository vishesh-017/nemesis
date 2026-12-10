import { useState } from 'react';
import { Check, Cpu, ShieldCheck, X } from 'lucide-react';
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
import type { Guardrail, RedTeamConfig, RedTeamResult } from '../types/conductor';
import { fmtUsd } from '../utils/format';

interface RedTeamModuleProps {
  redTeam: RedTeamResult;
  guardrails: Guardrail[];
  onRunRedTeam: (config: RedTeamConfig) => Promise<void>;
  onReviewGuardrail: (guardrailId: string, approve: boolean) => Promise<void>;
}

export function RedTeamModule({
  redTeam,
  guardrails,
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
  const [maxVol, setMaxVol] = useState(String(redTeam.config.max_volatility_pct));
  const [maxSlip, setMaxSlip] = useState(String(redTeam.config.max_slippage_bps));
  const [seed, setSeed] = useState(String(redTeam.config.seed));

  const isRunning = redTeam.status === 'RUNNING';
  const worst = redTeam.worst_case_scenario;

  const handleRun = async () => {
    await onRunRedTeam({
      ...redTeam.config,
      population_size: Math.max(8, Math.min(32, Number(popSize) || 16)),
      generations: Math.max(3, Math.min(25, Number(generations) || 10)),
      mutation_rate: Math.max(0.05, Math.min(0.6, Number(mutationRate) || 0.25)),
      min_crash_depth_pct: Math.max(5, Math.min(30, Number(minDepth) || 10)),
      max_crash_depth_pct: Math.max(15, Math.min(70, Number(maxDepth) || 52)),
      min_crash_speed_steps: Math.max(5, Math.min(20, Number(minSpeed) || 6)),
      max_crash_speed_steps: Math.max(15, Math.min(80, Number(maxSpeed) || 48)),
      max_volatility_pct: Math.max(120, Math.min(400, Number(maxVol) || 300)),
      max_slippage_bps: Math.max(30, Math.min(300, Number(maxSlip) || 180)),
      seed: Math.max(1, Number(seed) || 101),
    });
  };

  // Build overlaid evolving scenario path series for top 4 candidates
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

  const pendingGuardrails = guardrails.filter((g) => g.status === 'PENDING_APPROVAL');

  return (
    <section className="panel" aria-label="Red Team Genetic Algorithm">
      <div className="panel-header">
        <div className="panel-title-wrap">
          <span className="panel-title">6. Red Team Adversarial Search (Genetic Algorithm)</span>
          <span className="panel-subtitle">
            Bounded parameter evolution · worst-case discovery · human-approved guardrails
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
            <Cpu size={13} />
            {isRunning ? 'EVOLVING...' : 'EVOLVE RED TEAM'}
          </button>
        </div>
      </div>

      <div className="panel-body">
        {/* Bounded GA Controls */}
        <div
          style={{
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            padding: '10px',
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(115px, 1fr))',
            gap: '8px',
          }}
        >
          <div>
            <label className="field-label" htmlFor="rt-pop">Pop Size</label>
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
            <label className="field-label" htmlFor="rt-min-depth">Min Depth (%)</label>
            <input
              id="rt-min-depth"
              type="number"
              className="input"
              step="any"
              value={minDepth}
              onChange={(e) => setMinDepth(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="rt-max-depth">Max Depth (%)</label>
            <input
              id="rt-max-depth"
              type="number"
              className="input"
              step="any"
              value={maxDepth}
              onChange={(e) => setMaxDepth(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="rt-min-speed">Speed Min/Max</label>
            <div style={{ display: 'flex', gap: '4px' }}>
              <input
                id="rt-min-speed"
                type="number"
                className="input"
                step={1}
                value={minSpeed}
                onChange={(e) => setMinSpeed(e.target.value)}
                aria-label="Minimum crash speed steps"
              />
              <input
                id="rt-max-speed"
                type="number"
                className="input"
                step={1}
                value={maxSpeed}
                onChange={(e) => setMaxSpeed(e.target.value)}
                aria-label="Maximum crash speed steps"
              />
            </div>
          </div>
          <div>
            <label className="field-label" htmlFor="rt-max-vol">Max Vol (%)</label>
            <input
              id="rt-max-vol"
              type="number"
              className="input"
              step="any"
              value={maxVol}
              onChange={(e) => setMaxVol(e.target.value)}
            />
          </div>
          <div>
            <label className="field-label" htmlFor="rt-max-slip">Max Slip (bps)</label>
            <input
              id="rt-max-slip"
              type="number"
              className="input"
              step="any"
              value={maxSlip}
              onChange={(e) => setMaxSlip(e.target.value)}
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

        {/* Human-in-the-Loop Guardrail Governance */}
        <div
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
              <span>Guardrail Governance (Human Approval Required Before Activation)</span>
            </div>
            <span className="mono text-muted" style={{ fontSize: '11px' }}>
              {guardrails.filter((g) => g.status === 'ACTIVE').length} Active ·{' '}
              {pendingGuardrails.length} Pending
            </span>
          </div>

          {guardrails.length === 0 ? (
            <div className="text-muted" style={{ fontSize: '11.5px' }}>
              No guardrails proposed yet. Run Red Team GA evolution to discover worst-case scenarios and synthesize a proposed guardrail.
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
                          onClick={() => onReviewGuardrail(g.guardrail_id, true)}
                        >
                          <Check size={12} />
                          APPROVE GUARDRAIL
                        </button>
                        <button
                          type="button"
                          className="btn btn-xs btn-danger"
                          onClick={() => onReviewGuardrail(g.guardrail_id, false)}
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
                    Rationale: {g.rationale} · Est. Risk Reduction: {g.estimated_risk_reduction_pct}%
                  </div>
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
                  <div className="kpi-box-label">Adversarial Crash Depth</div>
                  <div className="kpi-box-val text-neg">
                    -{worst.crash_depth_pct.toFixed(1)}% / {worst.crash_speed_steps} steps
                  </div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Adversarial Vol / Slip</div>
                  <div className="kpi-box-val text-warn">
                    {worst.volatility_pct.toFixed(0)}% / {worst.slippage_bps.toFixed(1)} bps
                  </div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Protected Drawdown</div>
                  <div className="kpi-box-val text-warn">{worst.protected_drawdown_pct.toFixed(2)}%</div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Peak Margin Util</div>
                  <div className="kpi-box-val">{worst.peak_margin_util_pct.toFixed(1)}%</div>
                </div>
                <div className="kpi-box">
                  <div className="kpi-box-label">Funding Bleed</div>
                  <div className="kpi-box-val">{fmtUsd(worst.funding_bleed_usd, false, 2)}</div>
                </div>
              </div>
            )}

            <div className="grid-2">
              <div style={{ height: '240px', minWidth: 0 }}>
                <div className="field-label">
                  GA Evolution Convergence (Best &amp; Mean Worst-Case Score per Generation)
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={redTeam.generation_history}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis
                      dataKey="generation"
                      stroke="#64748b"
                      fontSize={10.5}
                      tickFormatter={(v: number) => `G${v}`}
                    />
                    <YAxis stroke="#64748b" fontSize={10.5} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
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
                  Top Evolved Stress Scenario Equity Paths (Protected Fleet)
                </div>
                <ResponsiveContainer width="100%" height="90%">
                  <LineChart data={pathChartData}>
                    <CartesianGrid stroke="#1c212c" strokeDasharray="3 3" />
                    <XAxis dataKey="step" stroke="#64748b" fontSize={10.5} />
                    <YAxis
                      stroke="#64748b"
                      fontSize={10.5}
                      domain={['auto', 'auto']}
                      tickFormatter={(v: number) => `$${(v / 1000).toFixed(0)}k`}
                    />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: '#0c0e13',
                        borderColor: '#2c3445',
                        fontSize: '11px',
                        fontFamily: 'JetBrains Mono, monospace',
                      }}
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

            {/* Candidate Genomes Table */}
            <div>
              <div className="field-label" style={{ marginBottom: '4px' }}>
                Top Evolved Adversarial Candidates
              </div>
              <div className="table-wrap" style={{ maxHeight: '220px', overflowY: 'auto' }}>
                <table className="term-table">
                  <thead>
                    <tr>
                      <th>Candidate</th>
                      <th>Gen</th>
                      <th className="num-right">Crash Depth</th>
                      <th className="num-right">Speed</th>
                      <th className="num-right">Vol</th>
                      <th className="num-right">Funding</th>
                      <th className="num-right">Slippage</th>
                      <th className="num-right">Corr</th>
                      <th className="num-right">Prot. DD</th>
                      <th className="num-right">Score</th>
                    </tr>
                  </thead>
                  <tbody>
                    {redTeam.top_candidates.map((c) => (
                      <tr key={c.candidate_id}>
                        <td className="mono">{c.candidate_id}</td>
                        <td className="mono">G{c.generation}</td>
                        <td className="num-right text-neg">-{c.crash_depth_pct.toFixed(1)}%</td>
                        <td className="num-right">{c.crash_speed_steps} steps</td>
                        <td className="num-right">{c.volatility_pct.toFixed(0)}%</td>
                        <td className="num-right">{c.funding_rate_bps.toFixed(1)} bps</td>
                        <td className="num-right">{c.slippage_bps.toFixed(1)} bps</td>
                        <td className="num-right">{c.btc_eth_correlation.toFixed(2)}</td>
                        <td className="num-right text-warn">{c.protected_drawdown_pct.toFixed(2)}%</td>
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
