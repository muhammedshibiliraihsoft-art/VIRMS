import React, { useEffect, useState } from 'react';
import { Car } from 'lucide-react';

export interface VehicleImageSlotProps {
  imageUrl?: string | null;
  alt: string;
  size?: 'card' | 'detail' | 'thumbnail';
  topLeftBadge?: React.ReactNode;
  topRightBadge?: React.ReactNode;
  interactive?: boolean;
  className?: string;
}

const SIZE_CONTAINER_CLASSES: Record<NonNullable<VehicleImageSlotProps['size']>, string> = {
  card: 'aspect-[4/3] w-full rounded-md',
  detail: 'aspect-[4/3] w-full rounded-xl',
  thumbnail: 'aspect-[4/3] w-20 sm:w-24 shrink-0 rounded-lg',
};

const ICON_SIZE_CLASSES: Record<NonNullable<VehicleImageSlotProps['size']>, string> = {
  card: 'h-7 w-7',
  detail: 'h-9 w-9',
  thumbnail: 'h-5 w-5',
};

export const VehicleImageSlot: React.FC<VehicleImageSlotProps> = ({
  imageUrl,
  alt,
  size = 'card',
  topLeftBadge,
  topRightBadge,
  interactive = true,
  className = '',
}) => {
  const [hasError, setHasError] = useState(false);

  useEffect(() => {
    setHasError(false);
  }, [imageUrl]);

  const showImage = Boolean(imageUrl && !hasError);
  const sizeClass = SIZE_CONTAINER_CLASSES[size];
  const iconClass = ICON_SIZE_CLASSES[size];

  return (
    <div
      className={`relative flex items-center justify-center overflow-hidden ${sizeClass} ${
        showImage
          ? 'border border-[#e5ddd4] bg-[#faf7f4] dark:border-zinc-700 dark:bg-zinc-900'
          : 'border border-dashed border-[#dfd4c8] bg-[#faf7f4] text-gray-300 transition group-hover:border-[#cbbcae] dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-600'
      } ${className}`}
    >
      {topLeftBadge ? (
        <div className="absolute left-2 top-2 z-10">{topLeftBadge}</div>
      ) : null}
      {topRightBadge ? (
        <div className="absolute right-2 top-2 z-10">{topRightBadge}</div>
      ) : null}

      {showImage ? (
        <img
          src={imageUrl!}
          alt={alt}
          loading="lazy"
          decoding="async"
          onError={() => setHasError(true)}
          className={`absolute inset-0 h-full w-full object-cover object-center ${
            interactive ? 'transition-transform duration-300 group-hover:scale-105' : ''
          }`}
        />
      ) : (
        <Car
          aria-hidden="true"
          className={`${iconClass} text-gray-300 dark:text-zinc-600 ${
            interactive ? 'transition-transform duration-200 group-hover:scale-105' : ''
          }`}
        />
      )}
    </div>
  );
};
