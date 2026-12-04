import React from 'react';

interface CarWashLoaderProps {
  title?: string;
  subtitle?: string;
  fullscreen?: boolean;
  compact?: boolean;
}

export const CarWashLoader: React.FC<CarWashLoaderProps> = ({
  title = 'Mullas Garage',
  subtitle = 'Connecting & syncing…',
  fullscreen = false,
  compact = false,
}) => {
  const emblemSize = compact ? 'h-16 w-16' : 'h-24 w-24';
  const ringOuterSize = compact ? 'h-20 w-20' : 'h-32 w-32';
  const ringInnerSize = compact ? 'h-[72px] w-[72px]' : 'h-28 w-28';

  const core = (
    <div className="flex flex-col items-center justify-center text-center">
      <div className={`relative flex items-center justify-center ${ringOuterSize}`}>
        {/* Floating soap bubbles */}
        <span
          className="cw-bubble h-2.5 w-2.5 left-1 top-3"
          style={{ '--cw-dur': '2.4s', '--cw-delay': '0s' } as React.CSSProperties}
          aria-hidden="true"
        />
        <span
          className="cw-bubble h-2 w-2 right-2 top-5"
          style={{ '--cw-dur': '2.9s', '--cw-delay': '0.6s' } as React.CSSProperties}
          aria-hidden="true"
        />
        <span
          className="cw-bubble h-3 w-3 right-4 bottom-3"
          style={{ '--cw-dur': '2.6s', '--cw-delay': '1.1s' } as React.CSSProperties}
          aria-hidden="true"
        />

        {/* Outer spinning water/foam ring */}
        <svg
          className={`cw-loader-ring-outer absolute ${ringOuterSize} text-[#0f97d0]`}
          viewBox="0 0 120 120"
          fill="none"
          aria-hidden="true"
        >
          <circle
            cx="60"
            cy="60"
            r="54"
            stroke="currentColor"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeDasharray="190 150"
            opacity="0.9"
          />
          <circle cx="98" cy="22" r="3" fill="#38bdf8" />
        </svg>

        {/* Inner counter-rotating ring */}
        <svg
          className={`cw-loader-ring-inner absolute ${ringInnerSize} text-sky-400`}
          viewBox="0 0 120 120"
          fill="none"
          aria-hidden="true"
        >
          <circle
            cx="60"
            cy="60"
            r="52"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeDasharray="75 245"
            opacity="0.7"
          />
        </svg>

        {/* Pulsing Glassy Logo + 3D Shine Sweep */}
        <div className={`cw-loader-logo-pulse relative ${emblemSize} rounded-full shadow-lg shadow-sky-500/25`}>
          <img
            src="/logo-glass.png"
            alt="Mullas Garage"
            className="h-full w-full rounded-full object-contain"
          />
          <span className="cw-shine-overlay" aria-hidden="true" />
        </div>
      </div>

      <div className="mt-4 space-y-1.5">
        <p className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">{title}</p>
        <p className="text-xs font-medium text-sky-700 dark:text-sky-300">{subtitle}</p>
      </div>

      {/* Sleek progress wave */}
      <div className="mt-3 h-1.5 w-40 overflow-hidden rounded-full bg-sky-100 dark:bg-slate-800" aria-hidden="true">
        <div className="cw-progress-bar-fill h-full w-1/2 rounded-full bg-gradient-to-r from-sky-400 via-[#0f97d0] to-cyan-300" />
      </div>
    </div>
  );

  if (fullscreen) {
    return (
      <main
        className="fixed inset-0 z-[70] flex items-center justify-center bg-sky-50/85 backdrop-blur-md dark:bg-slate-950/85 p-4"
        role="status"
        aria-live="polite"
      >
        <div className="rounded-3xl border border-sky-200/80 bg-white/90 px-8 py-7 shadow-2xl shadow-sky-500/15 backdrop-blur-xl dark:border-sky-900/50 dark:bg-slate-900/90">
          {core}
        </div>
      </main>
    );
  }

  return (
    <div className="flex min-h-[260px] w-full items-center justify-center p-6" role="status" aria-live="polite">
      {core}
    </div>
  );
};
