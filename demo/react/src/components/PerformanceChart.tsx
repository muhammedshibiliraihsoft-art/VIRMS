import React from 'react';

export interface MonthlyPerformancePoint {
  label: string;
  income: number;
  expense: number;
}

interface PerformanceChartProps {
  points: MonthlyPerformancePoint[] | null;
  isLoading: boolean;
  hasError: boolean;
}

const formatAxisValue = (value: number) => {
  if (Math.abs(value) >= 100000) {
    const rounded = Math.round((value / 100000) * 10) / 10;
    return `₹${Number.isInteger(rounded) ? rounded.toFixed(0) : rounded.toFixed(1)}L`;
  }
  if (Math.abs(value) >= 1000) return `₹${Math.round(value / 1000)}k`;
  return `₹${Math.round(value)}`;
};

export const PerformanceChart: React.FC<PerformanceChartProps> = ({ points, isLoading, hasError }) => {
  const valuesAvailable = points !== null && points.length === 8;
  const maximum = valuesAvailable ? Math.max(...points.flatMap((point) => [point.income, point.expense]), 0) : 0;
  const minimum = valuesAvailable ? Math.min(...points.flatMap((point) => [point.income, point.expense]), 0) : 0;
  const scaleMaximum = Math.max(1000, Math.ceil(maximum / 500) * 500);
  const scaleMinimum = Math.floor(minimum / 500) * 500;
  const chartTop = 4;
  const chartBottom = 146;
  const chartHeight = chartBottom - chartTop;
  const yFor = (value: number) => chartTop + (scaleMaximum - value) / (scaleMaximum - scaleMinimum) * chartHeight;
  const zeroY = yFor(0);
  const barWidth = 14;
  const barGap = 3;
  const groupWidth = 40;
  const groupOffset = (groupWidth - (barWidth * 2 + barGap)) / 2;

  return (
    <div className="dashboard-card-solid flex h-full flex-col justify-between rounded-[22px] p-4 sm:p-5">
      <div>
        <h3 className="text-sm font-bold leading-tight text-gray-950 dark:text-white sm:text-base">Monthly Income &amp; Expense</h3>
        <p className="mt-0.5 text-[11px] text-gray-500 dark:text-gray-400">Recorded Accounting events</p>
      </div>

      <div className="mt-2 flex flex-col sm:mt-2.5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
          <span className="whitespace-nowrap text-[11px] font-bold tracking-tight text-gray-800 dark:text-gray-200">Income and Expense</span>
          <div className="flex items-center gap-3 text-[10px] font-semibold sm:text-[11px]">
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-[2px] bg-[var(--theme-primary)]" />Income</span>
            <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-[2px] bg-[#18181b] dark:bg-zinc-200" />Expense</span>
          </div>
        </div>

        <div className="flex w-full items-stretch gap-2 sm:gap-3">
          <div className="relative h-[152px] w-10 shrink-0 select-none sm:h-[164px] sm:w-12" aria-hidden="true">
            {[0, 1, 2, 3, 4, 5].map((step) => {
              const value = scaleMaximum - (scaleMaximum - scaleMinimum) * step / 5;
              const yPercent = (yFor(value) / 150) * 100;
              return (
                <span
                  key={step}
                  style={{ top: `${yPercent}%` }}
                  className="absolute right-0 -translate-y-1/2 whitespace-nowrap text-[10px] font-medium tabular-nums text-gray-400 dark:text-zinc-500 sm:text-[11px]"
                >
                  {formatAxisValue(value)}
                </span>
              );
            })}
          </div>

          <div className="min-w-0 flex-1">
            <svg className="block h-[152px] w-full sm:h-[164px]" viewBox="0 0 320 150" preserveAspectRatio="none" role="img" aria-label="Monthly Accounting income and expense for the last eight months">
              <defs>
                <pattern id="monthlyIncomeStripe" patternUnits="userSpaceOnUse" width="6" height="6" patternTransform="rotate(45)">
                  <line x1="0" y1="0" x2="0" y2="6" stroke="#ffffff" strokeWidth="1.8" />
                </pattern>
              </defs>
              {[0, 1, 2, 3, 4, 5].map((step) => {
                const y = chartTop + step * (chartHeight / 5);
                return (
                  <line
                    key={step}
                    x1="0"
                    y1={y}
                    x2="320"
                    y2={y}
                    stroke="#e5e7eb"
                    strokeDasharray={step === 5 ? 'none' : '3 3'}
                    className="dark:stroke-zinc-800"
                  />
                );
              })}
              {scaleMinimum < 0 && <line x1="0" y1={zeroY} x2="320" y2={zeroY} stroke="#9ca3af" />}
              {valuesAvailable && points.map((point, index) => {
                const x = index * groupWidth + groupOffset;
                const incomeHeight = point.income !== 0 ? Math.max(2, Math.abs(yFor(point.income) - zeroY)) : 0;
                const expenseHeight = point.expense !== 0 ? Math.max(2, Math.abs(yFor(point.expense) - zeroY)) : 0;
                return <g key={`${point.label}-${index}`}>
                  {incomeHeight > 0 && <>
                    <rect x={x} y={point.income > 0 ? zeroY - incomeHeight : zeroY} width={barWidth} height={incomeHeight} rx="2" fill="var(--theme-primary)" />
                    <rect x={x} y={point.income > 0 ? zeroY - incomeHeight : zeroY} width={barWidth} height={incomeHeight} rx="2" fill="url(#monthlyIncomeStripe)" />
                  </>}
                  {expenseHeight > 0 && <rect x={x + barWidth + barGap} y={point.expense > 0 ? zeroY - expenseHeight : zeroY} width={barWidth} height={expenseHeight} rx="2" fill="#18181b" className="dark:fill-zinc-200" />}
                </g>;
              })}
            </svg>

            {valuesAvailable && (
              <div className="mt-1.5 grid grid-cols-8 text-center">
                {points.map((point, index) => (
                  <span
                    key={`${point.label}-${index}`}
                    className="truncate px-0.5 text-[10px] font-medium text-gray-500 dark:text-zinc-400 sm:text-[11px]"
                  >
                    {point.label}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        {!valuesAvailable && <p role="status" className="mt-2 text-center text-[11px] text-gray-500 dark:text-gray-400">
          {isLoading ? 'Loading monthly Accounting data…' : hasError ? 'Monthly Accounting data unavailable' : 'Monthly Accounting data unavailable'}
        </p>}
      </div>
    </div>
  );
};
