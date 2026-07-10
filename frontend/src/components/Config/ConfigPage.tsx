import { useEffect, useState } from 'react';
import { apiFetch } from '../../hooks/useApi';

interface ConfigWarning {
  field: string;
  original: number;
  clamped_to: number;
  range: [number, number];
}

interface ConfigApiResponse {
  config: Record<string, unknown>;
  warnings?: ConfigWarning[];
}

export function ConfigPage() {
  const [config, setConfig] = useState<Record<string, unknown> | null>(null);
  const [editText, setEditText] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [warnings, setWarnings] = useState<ConfigWarning[]>([]);

  useEffect(() => {
    apiFetch<ConfigApiResponse>('/config')
      .then((data) => {
        setConfig(data.config);
        setEditText(JSON.stringify(data.config, null, 2));
      })
      .catch(() => {});
  }, []);

  const save = async () => {
    setSaving(true);
    setMessage(null);
    setWarnings([]);
    try {
      const parsed = JSON.parse(editText);
      const res = await apiFetch<ConfigApiResponse>('/config', {
        method: 'PUT',
        body: JSON.stringify(parsed),
      });
      setConfig(res.config);
      setEditText(JSON.stringify(res.config, null, 2));
      if (res.warnings && res.warnings.length > 0) {
        setWarnings(res.warnings);
        setMessage({ type: 'success', text: 'Config saved (some values were clamped -- see warnings below).' });
      } else {
        setMessage({ type: 'success', text: 'Config saved and applied.' });
      }
    } catch (e) {
      setMessage({ type: 'error', text: e instanceof Error ? e.message : 'Save failed' });
    } finally {
      setSaving(false);
    }
  };

  const reset = () => {
    if (config) {
      setEditText(JSON.stringify(config, null, 2));
      setMessage(null);
      setWarnings([]);
    }
  };

  return (
    <div>
      <h2 className="page-title">Configuration</h2>

      <div className="card">
        <div className="config-actions">
          <button className="btn btn-primary" onClick={save} disabled={saving}>
            {saving ? 'Saving...' : 'Save & Apply'}
          </button>
          <button className="btn" onClick={reset}>Reset</button>
        </div>

        {message && (
          <div className={`config-message ${message.type === 'success' ? 'text-profit' : 'text-loss'}`}>
            {message.text}
          </div>
        )}

        {warnings.length > 0 && (
          <div className="config-warnings">
            <strong>Values clamped to safe ranges:</strong>
            <ul>
              {warnings.map((w, i) => (
                <li key={i}>
                  <code>{w.field}</code>: {w.original} was out of range
                  [{w.range[0]}, {w.range[1]}], clamped to <strong>{w.clamped_to}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}

        <textarea
          className="config-editor"
          value={editText}
          onChange={(e) => setEditText(e.target.value)}
          spellCheck={false}
        />
      </div>
    </div>
  );
}
