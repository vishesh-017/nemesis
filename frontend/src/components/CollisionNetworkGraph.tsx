import { useState } from 'react';
import type { CollisionReport } from '../types/conductor';
import { fmtUsd } from '../utils/format';

interface CollisionNetworkGraphProps {
  collision: CollisionReport;
}

export function CollisionNetworkGraph({ collision }: CollisionNetworkGraphProps) {
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const sources = collision.strategy_breakdown;
  const btcAsset = collision.assets.find((a) => a.asset === 'BTC-PERP')!;
  const ethAsset = collision.assets.find((a) => a.asset === 'ETH-PERP')!;

  const width = 820;
  const rowCount = Math.max(sources.length, 3);
  const height = Math.max(255, rowCount * 48 + 36);

  const srcX = 16;
  const srcW = 215;
  const srcH = 38;

  const assetX = 335;
  const assetW = 175;
  const assetH = 74;
  const btcY = Math.round(height * 0.28 - assetH / 2);
  const ethY = Math.round(height * 0.72 - assetH / 2);

  const portX = 595;
  const portW = 208;
  const portH = 122;
  const portY = Math.round(height / 2 - portH / 2);

  const spacing = (height - 24) / Math.max(sources.length, 1);

  const selectedSource = sources.find((s) => s.source_id === selectedId) ?? null;

  const corrColor =
    collision.correlated_cap_utilization_pct >= 95
      ? '#ef4444'
      : collision.correlated_cap_utilization_pct >= 78
        ? '#f59e0b'
        : '#10b981';

  return (
    <div
      style={{
        background: '#080a0f',
        border: '1px solid var(--border-subtle)',
        borderRadius: '2px',
        padding: '10px',
      }}
    >
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: '6px',
          flexWrap: 'wrap',
          gap: '8px',
        }}
      >
        <span className="field-label" style={{ marginBottom: 0 }}>
          Portfolio Exposure Network Graph (Bots &amp; Manual → Underlying Assets → Shared Risk Cluster)
        </span>
        <div style={{ display: 'flex', gap: '10px', fontSize: '10.5px' }} className="mono">
          <span style={{ color: '#34d399' }}>━ LONG</span>
          <span style={{ color: '#f87171' }}>━ SHORT</span>
          <span style={{ color: '#fbbf24' }}>┄ UNATTRIBUTED</span>
          <span style={{ color: '#93c5fd' }}>
            {collision.use_correlation_risk
              ? `ρ=${collision.effective_correlation.toFixed(2)} CORRELATED`
              : 'INDEPENDENT (ρ=0.00)'}
          </span>
        </div>
      </div>

      <div style={{ width: '100%', overflowX: 'auto' }}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          style={{ width: '100%', minWidth: '420px', height: 'auto', display: 'block' }}
          role="img"
          aria-label="Bot to underlying asset and shared portfolio exposure network graph"
        >
          {/* Edges: Sources -> Underlying Assets */}
          {sources.map((src, idx) => {
            const sy = 16 + idx * spacing + spacing / 2;
            const startX = srcX + srcW;
            const targetY = src.asset === 'BTC-PERP' ? btcY + assetH / 2 : ethY + assetH / 2;
            const endX = assetX;
            const midX = (startX + endX) / 2;
            const t = [0.32, 0.50, 0.68, 0.42, 0.60][idx % 5];
            const omt = 1 - t;
            const lx =
              omt ** 3 * startX +
              3 * omt ** 2 * t * midX +
              3 * omt * t ** 2 * midX +
              t ** 3 * endX;
            const ly =
              omt ** 3 * sy +
              3 * omt ** 2 * t * sy +
              3 * omt * t ** 2 * targetY +
              t ** 3 * targetY;

            const isHighlighted =
              selectedId === null ||
              selectedId === src.source_id ||
              selectedId === src.asset ||
              selectedId === 'PORTFOLIO';

            const strokeColor = !src.attributed
              ? '#f59e0b'
              : src.direction === 'LONG'
                ? '#10b981'
                : '#ef4444';

            const weightWidth = Math.max(
              1.5,
              Math.min(5.5, (src.gross_usd / Math.max(collision.total_gross_exposure_usd, 1)) * 16)
            );

            return (
              <g key={`edge_${src.source_id}`} opacity={isHighlighted ? 1 : 0.22}>
                <path
                  d={`M ${startX} ${sy} C ${midX} ${sy}, ${midX} ${targetY}, ${endX} ${targetY}`}
                  fill="none"
                  stroke={strokeColor}
                  strokeWidth={weightWidth}
                  strokeDasharray={src.attributed ? undefined : '5 3'}
                />
                <rect
                  x={lx - 26}
                  y={ly - 9}
                  width={52}
                  height={16}
                  rx={2}
                  fill="#0c0e13"
                  stroke="#1c212c"
                />
                <text
                  x={lx}
                  y={ly + 2}
                  textAnchor="middle"
                  fill={strokeColor}
                  fontSize="9.5"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {src.net_usd >= 0 ? '+' : '-'}${Math.round(Math.abs(src.net_usd) / 1000)}k
                </text>
              </g>
            );
          })}

          {/* Correlation bridge edge between BTC-PERP and ETH-PERP */}
          {collision.use_correlation_risk && (
            <g opacity={selectedId === null || selectedId === 'PORTFOLIO' ? 0.9 : 0.3}>
              <line
                x1={assetX + assetW / 2}
                y1={btcY + assetH}
                x2={assetX + assetW / 2}
                y2={ethY}
                stroke="#60a5fa"
                strokeWidth={1.5}
                strokeDasharray="4 3"
              />
              <rect
                x={assetX + assetW / 2 - 34}
                y={(btcY + assetH + ethY) / 2 - 9}
                width={68}
                height={18}
                rx={2}
                fill="#0c0e13"
                stroke="#2c3445"
              />
              <text
                x={assetX + assetW / 2}
                y={(btcY + assetH + ethY) / 2 + 3}
                textAnchor="middle"
                fill="#93c5fd"
                fontSize="9.5"
                fontFamily="JetBrains Mono, monospace"
              >
                ρ = {collision.effective_correlation.toFixed(2)}
              </text>
            </g>
          )}

          {/* Edges: Assets -> Combined Portfolio Cluster */}
          {[
            { sym: 'BTC-PERP', y: btcY + assetH / 2, net: btcAsset.net_exposure_usd },
            { sym: 'ETH-PERP', y: ethY + assetH / 2, net: ethAsset.net_exposure_usd },
          ].map((a) => {
            const startX = assetX + assetW;
            const endX = portX;
            const endY = portY + portH / 2;
            const midX = (startX + endX) / 2;
            const isHighlighted =
              selectedId === null || selectedId === a.sym || selectedId === 'PORTFOLIO';
            const edgeColor = a.net >= 0 ? '#10b981' : '#ef4444';
            return (
              <g key={`edge_port_${a.sym}`} opacity={isHighlighted ? 1 : 0.25}>
                <path
                  d={`M ${startX} ${a.y} C ${midX} ${a.y}, ${midX} ${endY}, ${endX} ${endY}`}
                  fill="none"
                  stroke={edgeColor}
                  strokeWidth={2.8}
                />
                <text
                  x={midX}
                  y={(a.y + endY) / 2 - 5}
                  textAnchor="middle"
                  fill="#94a3b8"
                  fontSize="9.5"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {a.sym === 'ETH-PERP' && collision.use_correlation_risk
                    ? `×${collision.effective_correlation.toFixed(2)}`
                    : '×1.00'}
                </text>
              </g>
            );
          })}

          {/* Left Column: Bot & Manual Source Nodes */}
          {sources.map((src, idx) => {
            const sy = 16 + idx * spacing + spacing / 2 - srcH / 2;
            const isSelected = selectedId === src.source_id;
            const borderCol = isSelected
              ? '#fbbf24'
              : !src.attributed
                ? '#f59e0b'
                : src.individual_status === 'BREACH'
                  ? '#ef4444'
                  : '#2c3445';
            const badgeText = !src.attributed
              ? 'UNATTRIB'
              : `${src.individual_utilization_pct?.toFixed(0) ?? 0}% ${src.individual_status}`;
            const badgeCol = !src.attributed
              ? '#fbbf24'
              : src.individual_status === 'BREACH'
                ? '#f87171'
                : '#34d399';

            return (
              <g
                key={src.source_id}
                style={{ cursor: 'pointer' }}
                onClick={() =>
                  setSelectedId(isSelected ? null : src.source_id)
                }
              >
                <rect
                  x={srcX}
                  y={sy}
                  width={srcW}
                  height={srcH}
                  rx={2}
                  fill={isSelected ? '#161a24' : '#0c0e13'}
                  stroke={borderCol}
                  strokeWidth={isSelected ? 1.8 : 1}
                />
                <text
                  x={srcX + 8}
                  y={sy + 15}
                  fill="#f1f5f9"
                  fontSize="10.5"
                  fontWeight="600"
                  fontFamily="Inter, sans-serif"
                >
                  {src.source_name.length > 22
                    ? `${src.source_name.slice(0, 21)}…`
                    : src.source_name}
                </text>
                <text
                  x={srcX + 8}
                  y={sy + 29}
                  fill={src.direction === 'LONG' ? '#34d399' : '#f87171'}
                  fontSize="10"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {src.direction} {fmtUsd(src.gross_usd)}
                </text>
                <text
                  x={srcX + srcW - 7}
                  y={sy + 29}
                  textAnchor="end"
                  fill={badgeCol}
                  fontSize="9.5"
                  fontWeight="600"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {badgeText}
                </text>
              </g>
            );
          })}

          {/* Middle Column: Asset Nodes */}
          {[
            { summary: btcAsset, y: btcY },
            { summary: ethAsset, y: ethY },
          ].map(({ summary, y }) => {
            const isSelected = selectedId === summary.asset;
            const utilColor =
              summary.net_cap_utilization_pct >= 95
                ? '#ef4444'
                : summary.net_cap_utilization_pct >= 75
                  ? '#f59e0b'
                  : '#10b981';
            return (
              <g
                key={summary.asset}
                style={{ cursor: 'pointer' }}
                onClick={() =>
                  setSelectedId(isSelected ? null : summary.asset)
                }
              >
                <rect
                  x={assetX}
                  y={y}
                  width={assetW}
                  height={assetH}
                  rx={2}
                  fill={isSelected ? '#161a24' : '#0e1118'}
                  stroke={isSelected ? '#fbbf24' : utilColor}
                  strokeWidth={1.4}
                />
                <text
                  x={assetX + 10}
                  y={y + 18}
                  fill="#f1f5f9"
                  fontSize="11.5"
                  fontWeight="700"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {summary.asset}
                </text>
                <text
                  x={assetX + assetW - 10}
                  y={y + 18}
                  textAnchor="end"
                  fill={utilColor}
                  fontSize="10"
                  fontWeight="600"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {summary.net_cap_utilization_pct.toFixed(1)}% CAP
                </text>
                <text
                  x={assetX + 10}
                  y={y + 37}
                  fill={summary.net_exposure_usd >= 0 ? '#34d399' : '#f87171'}
                  fontSize="10.5"
                  fontFamily="JetBrains Mono, monospace"
                >
                  Net: {fmtUsd(summary.net_exposure_usd, true)}
                </text>
                <text
                  x={assetX + 10}
                  y={y + 53}
                  fill="#94a3b8"
                  fontSize="10"
                  fontFamily="JetBrains Mono, monospace"
                >
                  Gross: {fmtUsd(summary.gross_exposure_usd)}
                </text>
                <text
                  x={assetX + 10}
                  y={y + 66}
                  fill="#64748b"
                  fontSize="9.5"
                  fontFamily="JetBrains Mono, monospace"
                >
                  Net Cap: {fmtUsd(summary.net_cap_usd)}
                </text>
              </g>
            );
          })}

          {/* Right Column: Shared Portfolio Cluster Node */}
          <g
            style={{ cursor: 'pointer' }}
            onClick={() =>
              setSelectedId(selectedId === 'PORTFOLIO' ? null : 'PORTFOLIO')
            }
          >
            <rect
              x={portX}
              y={portY}
              width={portW}
              height={portH}
              rx={2}
              fill={selectedId === 'PORTFOLIO' ? '#161a24' : '#0e1118'}
              stroke={corrColor}
              strokeWidth={1.8}
            />
            <text
              x={portX + 10}
              y={portY + 20}
              fill="#f1f5f9"
              fontSize="11"
              fontWeight="700"
              fontFamily="JetBrains Mono, monospace"
            >
              SHARED PORTFOLIO CAP
            </text>
            <text
              x={portX + 10}
              y={portY + 38}
              fill={corrColor}
              fontSize="13"
              fontWeight="700"
              fontFamily="JetBrains Mono, monospace"
            >
              {fmtUsd(collision.correlated_directional_exposure_usd)} (
              {collision.correlated_cap_utilization_pct.toFixed(1)}%)
            </text>
            <text
              x={portX + 10}
              y={portY + 56}
              fill="#94a3b8"
              fontSize="10"
              fontFamily="JetBrains Mono, monospace"
            >
              Cap: {fmtUsd(collision.correlated_cap_usd)} ·{' '}
              {collision.use_correlation_risk ? `ρ=${collision.effective_correlation.toFixed(2)}` : 'ρ=0.00'}
            </text>
            <text
              x={portX + 10}
              y={portY + 74}
              fill="#94a3b8"
              fontSize="10"
              fontFamily="JetBrains Mono, monospace"
            >
              Gross: {fmtUsd(collision.total_gross_exposure_usd)} / {fmtUsd(collision.gross_cap_usd)}
            </text>
            <text
              x={portX + 10}
              y={portY + 92}
              fill="#fbbf24"
              fontSize="9.5"
              fontFamily="JetBrains Mono, monospace"
            >
              Manual Blind Spot: {fmtUsd(collision.unattributed_manual_gross_usd)}
            </text>
            <text
              x={portX + 10}
              y={portY + 110}
              fill={collision.illusion_of_safety_detected ? '#f87171' : '#34d399'}
              fontSize="9.5"
              fontWeight="700"
              fontFamily="JetBrains Mono, monospace"
            >
              {collision.illusion_of_safety_detected
                ? 'STATUS: COLLISION DETECTED'
                : 'STATUS: WITHIN SHARED CAP'}
            </text>
          </g>
        </svg>
      </div>

      {/* Interactive Node Inspection Strip */}
      <div
        className="mono text-sec"
        style={{
          marginTop: '6px',
          paddingTop: '6px',
          borderTop: '1px solid var(--border-subtle)',
          fontSize: '11px',
          display: 'flex',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: '8px',
        }}
      >
        {selectedSource ? (
          <span>
            <strong>{selectedSource.source_name}</strong> ({selectedSource.attributed ? 'Attributed Strategy' : 'Unattributed Manual'}):{' '}
            {selectedSource.asset} {selectedSource.direction} {fmtUsd(selectedSource.gross_usd)} ({selectedSource.share_of_gross_pct.toFixed(1)}% of total gross)
            {selectedSource.individual_limit_usd !== null &&
              ` · Individual Cap ${fmtUsd(selectedSource.individual_limit_usd)} (${selectedSource.individual_utilization_pct?.toFixed(1)}% ${selectedSource.individual_status})`}
          </span>
        ) : (
          <span>
            Click any bot, manual position, asset, or portfolio node to isolate its exposure links.
          </span>
        )}
        {selectedId && (
          <button
            type="button"
            className="btn btn-xs"
            onClick={() => setSelectedId(null)}
          >
            CLEAR FOCUS
          </button>
        )}
      </div>
    </div>
  );
}
