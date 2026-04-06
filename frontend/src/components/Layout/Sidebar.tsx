import { NavLink } from 'react-router-dom';

const links = [
  { to: '/', label: 'Dashboard', icon: '>' },
  { to: '/positions', label: 'Positions', icon: '>' },
  { to: '/journal', label: 'Journal', icon: '>' },
  { to: '/backtest', label: 'Backtest', icon: '>' },
  { to: '/config', label: 'Config', icon: '>' },
  { to: '/logs', label: 'Logs', icon: '>' },
];

export function Sidebar() {
  return (
    <nav className="sidebar">
      <div className="sidebar-brand">
        <span className="brand-text">GODZILLA</span>
        <span className="brand-sub">BOT</span>
      </div>
      <div className="sidebar-links">
        {links.map((link) => (
          <NavLink
            key={link.to}
            to={link.to}
            className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
            end={link.to === '/'}
          >
            <span className="link-icon">{link.icon}</span>
            {link.label}
          </NavLink>
        ))}
      </div>
    </nav>
  );
}
