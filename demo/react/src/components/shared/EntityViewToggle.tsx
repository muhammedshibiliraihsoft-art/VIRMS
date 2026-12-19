import React from 'react';
import { LayoutGrid, List } from 'lucide-react';

export type EntityViewMode = 'cards' | 'rows';

interface EntityViewToggleProps {
  value: EntityViewMode;
  onChange: (mode: EntityViewMode) => void;
  className?: string;
}

export const EntityViewToggle: React.FC<EntityViewToggleProps> = ({
  value,
  onChange,
  className = '',
}) => (
  <div
    role="group"
    aria-label="List layout view"
    className={`hidden md:inline-flex items-center rounded-lg border border-[#e2d8ce] bg-white p-0.5 dark:border-zinc-700 dark:bg-zinc-900 ${className}`}
  >
    <button
      type="button"
      aria-pressed={value === 'cards'}
      onClick={() => onChange('cards')}
      className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-bold transition cursor-pointer ${
        value === 'cards'
          ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
          : 'text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white'
      }`}
    >
      <LayoutGrid className="h-3 w-3" />
      <span>Cards</span>
    </button>
    <button
      type="button"
      aria-pressed={value === 'rows'}
      onClick={() => onChange('rows')}
      className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-bold transition cursor-pointer ${
        value === 'rows'
          ? 'bg-[#18181b] text-white dark:bg-white dark:text-black'
          : 'text-gray-600 hover:text-gray-900 dark:text-gray-400 dark:hover:text-white'
      }`}
    >
      <List className="h-3 w-3" />
      <span>Rows</span>
    </button>
  </div>
);

export default EntityViewToggle;
