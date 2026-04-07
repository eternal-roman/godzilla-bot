import { Outlet } from 'react-router-dom';
import { Sidebar } from './Sidebar';
import { StatusBar } from './StatusBar';
import { useWebSocket } from '../../hooks/useWebSocket';
import { useStatusPoll } from '../../hooks/useStatusPoll';

export function AppShell() {
  useWebSocket();
  useStatusPoll();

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
