import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { AppShell } from './components/Layout/AppShell';
import { DashboardPage } from './components/Dashboard/DashboardPage';
import { PositionsPage } from './components/Positions/PositionsPage';
import { JournalPage } from './components/Journal/JournalPage';
import { BacktestPage } from './components/Backtest/BacktestPage';
import { ConfigPage } from './components/Config/ConfigPage';
import { LogsPage } from './components/Logs/LogsPage';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<DashboardPage />} />
          <Route path="/positions" element={<PositionsPage />} />
          <Route path="/journal" element={<JournalPage />} />
          <Route path="/backtest" element={<BacktestPage />} />
          <Route path="/config" element={<ConfigPage />} />
          <Route path="/logs" element={<LogsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;
