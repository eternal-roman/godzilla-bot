// Right-facing blocky T-Rex breathing blue/white fire
// Rendered with CSS classes for green body + blue/white fire coloring

export function DinoAscii() {
  return (
    <div className="dino-container">
      <pre className="dino-art">
        <span className="dino-body">{`
                ████████
               ██      ██
               █  ██    █
               █  ██    ██████
               ██           ██`}</span>
        <span className="dino-fire">{`  ░░▒▒▓▓██`}</span>
        {`
`}<span className="dino-body">{`    ██          █████████`}</span><span className="dino-fire">{`░░▒▒▓██`}</span>
        {`
`}<span className="dino-body">{`     ████████████████████`}</span><span className="dino-fire">{`░▒▓█`}</span>
        {`
`}<span className="dino-body">{`       ██████████████████
         ██    ██     ██
         ██    ██      ██
        ██ █   ██ █   ██ █
        █  █   █  █   █  █
        ████   ████   ████`}</span>
      </pre>
      <div className="dino-label">GODZILLABOT</div>
      <div className="dino-sublabel">Hunting for alpha...</div>
    </div>
  );
}
