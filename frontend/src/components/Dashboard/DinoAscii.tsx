// Right-facing 🦖 T-Rex with blue/white fire breath
// Designed to match the emoji proportions: upright stance, round back,
// tiny arms, thick tail, open mouth. Placed in sidebar as brand anchor.

export function DinoAscii() {
  return (
    <div className="dino-widget">
      <pre className="dino-art" aria-hidden="true">
        <span className="dino-fire">{`         ░▒▓██████`}</span>{`
`}<span className="dino-fire">{`        ░▒▓████`}</span>{`
`}<span className="dino-body">{`  ████████`}</span><span className="dino-fire">{`░▒▓██`}</span>{`
`}<span className="dino-body">{` ██ ▓▓  ████`}</span>{`
`}<span className="dino-body">{` ██ ▓▓   ███`}</span>{`
`}<span className="dino-body">{` ████████████`}</span>{`
`}<span className="dino-body">{`  ███████████`}</span>{`
`}<span className="dino-body">{`  ██`}</span>{`
`}<span className="dino-body">{`  ████████`}</span>{`
`}<span className="dino-body">{`  █████████`}</span>{`
`}<span className="dino-body">{` ███████████`}</span>{`
`}<span className="dino-body">{` ████████████`}</span>{`
`}<span className="dino-body">{` ██ ████  ███`}</span>{`
`}<span className="dino-body">{` █   ██    ██`}</span>{`
`}<span className="dino-body">{` ██  ██    ██`}</span>{`
`}<span className="dino-body">{` ███ ███  ███`}</span>
      </pre>
    </div>
  );
}
