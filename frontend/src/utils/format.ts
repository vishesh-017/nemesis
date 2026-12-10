export function fmtUsd(value: number, signed = false, decimals = 0): string {
  const abs = Math.abs(value);
  const formatted = abs.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
  if (signed) {
    return `${value >= 0 ? '+' : '-'}$${formatted}`;
  }
  return `${value < 0 ? '-' : ''}$${formatted}`;
}

export function fmtPrice(value: number): string {
  return `$${value.toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

export function fmtPct(value: number, signed = false, decimals = 2): string {
  const str = Math.abs(value).toFixed(decimals);
  if (signed) {
    return `${value >= 0 ? '+' : '-'}${str}%`;
  }
  return `${value < 0 ? '-' : ''}${str}%`;
}

export function fmtBps(value: number, signed = false): string {
  const str = Math.abs(value).toFixed(2);
  if (signed) {
    return `${value >= 0 ? '+' : '-'}${str} bps`;
  }
  return `${value < 0 ? '-' : ''}${str} bps`;
}

export function fmtCountdown(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  return [hrs, mins, secs].map((v) => String(v).padStart(2, '0')).join(':');
}

export function fmtShortTime(tsSeconds: number): string {
  const d = new Date(tsSeconds * 1000);
  return d.toISOString().slice(11, 19);
}
