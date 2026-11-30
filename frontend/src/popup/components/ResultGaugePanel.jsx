import { useEffect, useState } from 'react';

const SEGMENTS = 40;
const START = -135;
const SWEEP = 270;
const COUNT_MS = 1000;
const tones = ['very-low', 'low', 'middle', 'high', 'very-high'];

function polar(radius, degrees) {
  const radians = (degrees * Math.PI) / 180;
  return [90 + radius * Math.sin(radians), 90 - radius * Math.cos(radians)];
}

function prefersReducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
}

// Cuenta de 0 al valor final al mismo ritmo que la aguja; con movimiento reducido, valor fijo.
function useCountUp(target) {
  const [shown, setShown] = useState(() => (prefersReducedMotion() ? target : 0));
  useEffect(() => {
    if (prefersReducedMotion()) { setShown(target); return undefined; }
    let frame;
    const started = performance.now();
    const tick = (now) => {
      const progress = Math.min(1, (now - started) / COUNT_MS);
      setShown(Math.round(target * (1 - (1 - progress) ** 3)));
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return shown;
}

function Segment({ index, on }) {
  const angle = START + ((index + .5) * SWEEP) / SEGMENTS;
  const [x1, y1] = polar(58, angle);
  const [x2, y2] = polar(70, angle);
  return <line className={`result-gauge-segment${on ? ' result-gauge-segment--on' : ''}`} style={on ? { '--i': index } : undefined} x1={x1} y1={y1} x2={x2} y2={y2} />;
}

function Dial({ value }) {
  const lit = Math.round((value / 100) * SEGMENTS);
  const needle = START + (value / 100) * SWEEP;
  return <svg viewBox="0 0 180 180" aria-hidden="true">
    <g className="result-gauge-reticle-spin">
      <circle className="result-gauge-reticle" cx="90" cy="90" r="48" strokeDasharray="2 5" />
    </g>
    <path className="result-gauge-reticle" d="M90 30v12M90 138v12M30 90h12M138 90h12" />
    {Array.from({ length: SEGMENTS }, (_, index) => <Segment key={index} index={index} on={index < lit} />)}
    {Array.from({ length: 11 }, (_, step) => {
      const angle = START + step * (SWEEP / 10);
      const major = step % 5 === 0;
      const [x1, y1] = polar(74, angle);
      const [x2, y2] = polar(major ? 82 : 78, angle);
      return <line key={step} className={`result-gauge-tick${major ? ' result-gauge-tick--major' : ''}`} x1={x1} y1={y1} x2={x2} y2={y2} />;
    })}
    {[0, 50, 100].map((mark) => {
      const [x, y] = polar(90, START + (mark / 100) * SWEEP);
      return <text key={mark} className="result-gauge-scale" x={x} y={y + 3} textAnchor="middle">{mark}</text>;
    })}
    {/* La aguja se dibuja vertical y se gira: así puede barrer el arco desde 0. */}
    <g className="result-gauge-needle-arm" style={{ '--needle': `${needle}deg` }}>
      <line className="result-gauge-needle" x1="90" y1="46" x2="90" y2="37" />
    </g>
  </svg>;
}

export default function ResultGaugePanel({ level, percentage, className = '' }) {
  const rank = level ? tones.indexOf(level.tone) : -1;
  const counted = useCountUp(level?.value ?? 0);
  // Cifras del valor final: fijan el tamaño y el ancho del número (no se mueve mientras cuenta).
  const digits = String(Math.round(level?.value ?? 0)).length;
  return <div className={`result-panel hud-panel ${className} ${level ? `result-panel--gauge result-panel--${level.tone}` : 'result-panel--empty'}`}>
    {level ? <>
      <div className="result-summary">
        <div className="result-gauge">
          <Dial value={level.value} />
          {/* Cifras y «%» forman un bloque centrado en el dial; su tamaño depende de las cifras. */}
          <span className={`result-gauge-value result-gauge-value--d${digits}`} aria-label={`${percentage} de probabilidad de ser falsa`}>
            <span aria-hidden="true"><span className="result-gauge-digits" style={{ minWidth: `${digits}ch` }}>{counted}</span><small>%</small></span>
          </span>
          {/* Bajo la regla 0/100, en el hueco inferior del arco: no pisa los segmentos. */}
          <span className="result-gauge-caption" aria-hidden="true">Probabilidad<br />de ser falsa</span>
        </div>
        <div className="result-verdict">
          <p className="result-verdict-label">{level.label}</p>
          <div className="w-full" aria-hidden="true">
            <div className="level-scale">{tones.map((tone, index) => <span key={tone} className={index <= rank ? 'on' : ''} style={{ '--i': index }} />)}</div>
            <span className="hud-readout mt-1.5 block">Nivel {rank + 1}/5</span>
          </div>
        </div>
      </div>
    </> : <p className="hud-readout text-sm">Resultado unificado no disponible</p>}
  </div>;
}
