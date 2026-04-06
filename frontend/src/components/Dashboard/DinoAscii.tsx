// Right-facing 🦖 T-Rex with blue/white fire breath
// Large format — anchored at the bottom of the sidebar

export function DinoAscii() {
  return (
    <div className="dino-widget">
      <pre className="dino-art" aria-hidden="true">
<span className="dino-body">{`                ██████████
              ██          ██
              █   ██       █
              █   ██       █████`}</span>
{`
`}<span className="dino-body">{`              ██               █`}</span><span className="dino-fire">{` ░░▒▓████`}</span>
{`
`}<span className="dino-body">{`               █████████       █`}</span><span className="dino-fire">{`░▒▓███`}</span>
{`
`}<span className="dino-body">{`                 ████████████████`}</span><span className="dino-fire">{`░▒▓█`}</span>
{`
`}<span className="dino-body">{`                  ██████████████████
                   ████████████████
                    ██
                  ██████
                 ████████
                ██████████
               ████████████
              ██████████████
             ████████████████
             █████   ██  █████
             ███     ██    ███
             ███     ██    ███
            █████   ████  █████`}</span>
      </pre>
    </div>
  );
}
