export function formatCurrency(val?: number): string {
  if (val === undefined || val === null || isNaN(val)) return '₹0';
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(val);
}

export function formatCompact(val: number): string {
  if (val === undefined || val === null || isNaN(val)) return '₹0';
  const abs = Math.abs(val);
  const prefix = val < 0 ? '-₹' : '₹';
  if (abs >= 10000000) {
    return `${prefix}${(abs / 10000000).toFixed(2)}Cr`;
  }
  if (abs >= 100000) {
    return `${prefix}${(abs / 100000).toFixed(2)}L`;
  }
  if (abs >= 1000) {
    return `${prefix}${(abs / 1000).toFixed(1)}k`;
  }
  return `${prefix}${Math.round(abs)}`;
}
