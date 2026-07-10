export function formatCurrency(value: number, decimals = 2): string {
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(value);
}

export function formatPct(value: number, decimals = 1): string {
  // Treat -0 / tiny negatives that round to 0 as positive zero so the
  // prefix is '+0.0%' rather than '-0.0%'. Only attach '+' for strictly
  // positive values; leave negatives to render their own minus sign.
  const rounded = Number(value.toFixed(decimals));
  if (rounded > 0) return `+${rounded.toFixed(decimals)}%`;
  if (rounded < 0) return `${rounded.toFixed(decimals)}%`;
  return `+${(0).toFixed(decimals)}%`;
}

export function formatQty(value: number): string {
  if (value >= 1) return value.toFixed(4);
  if (value >= 0.01) return value.toFixed(6);
  return value.toFixed(8);
}

export function formatTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleTimeString('en-US', { hour12: false });
}

export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString('en-US', {
    month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit',
    hour12: false,
  });
}

export function formatUptime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}
