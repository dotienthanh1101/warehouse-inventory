export default function BoxEvidence({ url, bounds, width, height, label, excluded = [] }) {
  const [x1, y1, x2, y2] = bounds;
  const pad = Math.max(8, Math.min(x2 - x1, y2 - y1) * 0.05);
  const left = Math.max(0, x1 - pad);
  const top = Math.max(0, y1 - pad);
  const right = Math.min(width, x2 + pad);
  const bottom = Math.min(height, y2 + pad);
  return <div className="duplicate-evidence">
    <strong>{label}</strong>
    <svg role="img" aria-label={label} viewBox={`${left} ${top} ${right - left} ${bottom - top}`}>
      <image href={url} x="0" y="0" width={width} height={height} />
      {excluded.map(([a,b,c,d], index) => <rect key={index} x={a} y={b} width={c-a} height={d-b}
        fill="#64748b" fillOpacity=".65" stroke="#475569" strokeDasharray="5 4" vectorEffect="non-scaling-stroke"/>)}
      <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1}
        fill="none" stroke="#f59e0b" strokeWidth="4" vectorEffect="non-scaling-stroke" />
    </svg>
    {!!excluded.length && <small className="hint">Vùng xám: không dùng khi so sánh.</small>}
    <a href={url} target="_blank" rel="noopener noreferrer">Mở ảnh đầy đủ</a>
  </div>;
}

// Chỉ tự chấp nhận khi cả vùng và các marker được gán đều rõ ràng.
