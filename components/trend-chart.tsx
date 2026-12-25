"use client";
import { useState } from "react";
import styles from "./insights.module.css";

export type Point = { period: string; mean: number | null };

/** One-series line chart with a hover/focus tooltip and a table view underneath. */
export default function TrendChart({ points, unit, label }: { points: Point[]; unit: string; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const valid = points.filter((p) => p.mean !== null) as { period: string; mean: number }[];
  if (valid.length < 2) return <p className={styles.note}>Not enough values to draw a trend.</p>;
  const W = 720, H = 260, L = 60, R = 36, T = 16, B = 40; // R leaves room for the last year label
  const max = Math.max(...valid.map((p) => p.mean)) * 1.1 || 1;
  // Enough digits that small values (0.044 → 0.076) do not all print as "0.0".
  const digits = max < 0.2 ? 3 : max < 2 ? 2 : max < 10 ? 1 : 0;
  const num = (v: number) => v.toFixed(Math.max(digits, 1));
  const x = (i: number) => L + (i * (W - L - R)) / (valid.length - 1);
  const y = (v: number) => T + (1 - v / max) * (H - T - B);
  const path = valid.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.mean).toFixed(1)}`).join(" ");
  const step = Math.ceil(valid.length / 6);
  const h = hover === null ? null : valid[hover];
  return (
    <figure style={{ margin: 0 }}>
      <svg className={styles.chart} viewBox={`0 0 ${W} ${H}`} aria-label={`${label} line chart`}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - R} y1={y(max * f)} y2={y(max * f)} stroke="#e3eaf3" />
            <text x={L - 8} y={y(max * f) + 5} textAnchor="end">{(max * f).toFixed(digits)}</text>
          </g>
        ))}
        <path d={path} fill="none" stroke="#246bfe" strokeWidth={2} />
        {valid.map((p, i) => (
          <g key={p.period}>
            <rect x={x(i) - 14} y={T} width={28} height={H - T - B} fill="transparent" onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)} />
            <circle cx={x(i)} cy={y(p.mean)} r={hover === i ? 6 : 4} fill="#246bfe" stroke="#fff" strokeWidth={2} />
            {i % step === 0 || i === valid.length - 1 ? (
              <text x={x(i)} y={H - 12} textAnchor="middle">{p.period}</text>
            ) : null}
          </g>
        ))}
        {h && hover !== null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="#9fb3cc" strokeDasharray="3 3" />
            <rect x={Math.min(x(hover) + 8, W - 200)} y={T} width={190} height={30} rx={6} fill="#203c5e" />
            <text x={Math.min(x(hover) + 16, W - 192)} y={T + 21} style={{ fill: "#fff" }}>
              {h.period}: {num(h.mean)}{unit ? ` ${unit}` : ""}
            </text>
          </g>
        )}
      </svg>
      <figcaption className={styles.note}>{label}{unit ? ` (${unit})` : ""}</figcaption>
      <details className={styles.details}>
        <summary>Show as a table</summary>
        <table className={styles.table}>
          <thead><tr><th>Period</th><th>Average{unit ? ` (${unit})` : ""}</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.period}><td>{p.period}</td><td>{p.mean === null ? "no data" : num(p.mean)}</td></tr>)}</tbody>
        </table>
      </details>
    </figure>
  );
}
