import { Outlet } from 'react-router-dom';
import { Sidebar } from './Sidebar';
import { StatusBar } from './StatusBar';
import { useWebSocket } from '../../hooks/useWebSocket';

export function AppShell() {
  useWebSocket();

  return (
    <div className="app-shell">
      <Sidebar />
      <div className="main-content">
        <main className="page-content">
          <Outlet />
        </main>
        <StatusBar />
      </div>
    </div>
  );
}
