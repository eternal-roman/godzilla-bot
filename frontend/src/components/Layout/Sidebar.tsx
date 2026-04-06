import { NavLink } from 'react-router-dom';
import { DinoAscii } from '../Dashboard/DinoAscii';

const links = [
  { to: '/', label: 'Dashboard', key: 'dash' },
  { to: '/positions', label: 'Positions', key: 'pos' },
  { to: '/journal', label: 'Journal', key: 'jour' },
  { to: '/backtest', label: 'Backtest', key: 'back' },
  { to: '/config', label: 'Config', key: 'conf' },
  { to: '/logs', label: 'Logs', key: 'logs' },
];

export function Sidebar() {
  return (
    <nav className="sidebar">
      <div className="sidebar-brand">
        <span className="brand-text">GODZILLA</span>
        <span className="brand-sub">BOT</span>
        <span className="brand-ver">v0.2.0</span>
      </div>
      <div className="sidebar-links">
        {links.map((link) => (
          <NavLink
            key={link.key}
            to={link.to}
            className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
            end={link.to === '/'}
          >
            {link.label}
          </NavLink>
        ))}
      </div>
      <div className="sidebar-dino">
        <DinoAscii />
      </div>
    </nav>
  );
}
