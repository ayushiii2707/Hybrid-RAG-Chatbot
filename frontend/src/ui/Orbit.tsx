/** The app's mark: one centre, with things moving around it. */
export function OrbitMark({ moving = false }: { moving?: boolean }) {
  return (
    <svg viewBox="0 0 32 32" className="orbit-mark" data-moving={moving} aria-hidden>
      <circle cx="16" cy="16" r="11.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <circle cx="16" cy="16" r="4.5" className="orbit-core" />
      <g className="orbit-spin">
        <circle cx="16" cy="4.5" r="3.5" fill="currentColor" />
      </g>
    </svg>
  );
}

const RINGS = [
  { radius: 62, moons: [0] },
  { radius: 112, moons: [40, 205] },
  { radius: 168, moons: [110, 250, 330] },
  { radius: 230, moons: [] },
];

/** The same idea, large, for the panel beside the sign-in form. */
export function OrbitArt() {
  return (
    <svg viewBox="-240 -240 480 480" className="orbit-art" aria-hidden>
      {RINGS.map(({ radius, moons }) => (
        <g key={radius} className="orbit-ring">
          <circle r={radius} fill="none" stroke="currentColor" strokeOpacity="0.28" />
          {moons.map((angle) => (
            <circle
              key={angle}
              cx={radius * Math.cos((angle * Math.PI) / 180)}
              cy={radius * Math.sin((angle * Math.PI) / 180)}
              r={radius > 150 ? 4 : 6}
              fill="currentColor"
            />
          ))}
        </g>
      ))}
      <circle r="20" className="orbit-core" />
    </svg>
  );
}
