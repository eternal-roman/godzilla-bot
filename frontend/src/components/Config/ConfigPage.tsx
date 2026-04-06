import { useEffect, useState } from 'react';
import { apiFetch } from '../../hooks/useApi';

export function ConfigPage() {
  const [config, setConfig] = useState<Record<string, unknown> | null>(null);
  const [editText, setEditText] = useState('');
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  useEffect(() => {
    apiFetch<{ config: Record<string, unknown> }>('/config')
      .then((data) => {
        setConfig(data.config);
        setEditText(JSON.stringify(data.config, null, 2));
      })
      .catch(() => {});
  }, []);

  const save = async () => {
    setSaving(true);
    setMessage(null);
    try {
      const parsed = JSON.parse(editText);
      const res = await apiFetch<{ config: Record<string, unknown> }>('/config', {
        method: 'PUT',
        body: JSON.stringify(parsed),
      });
      setConfig(res.config);
      setEditText(JSON.stringify(res.config, null, 2));
      setMessage({ type: 'success', text: 'Config saved and applied.' });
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
