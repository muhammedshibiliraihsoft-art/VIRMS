import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Car, X } from 'lucide-react';

export interface VehicleImageSlotProps {
  imageUrl?: string | null;
  alt: string;
  size?: 'card' | 'detail' | 'thumbnail';
  topLeftBadge?: React.ReactNode;
  topRightBadge?: React.ReactNode;
  interactive?: boolean;
  enableLightbox?: boolean;
  lightboxCaption?: React.ReactNode;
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
  enableLightbox = false,
  lightboxCaption,
  className = '',
}) => {
  const [hasError, setHasError] = useState(false);
  const [lightboxOpen, setLightboxOpen] = useState(false);

  useEffect(() => {
    setHasError(false);
    setLightboxOpen(false);
  }, [imageUrl]);

  useEffect(() => {
    if (!lightboxOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setLightboxOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [lightboxOpen]);

  const showImage = Boolean(imageUrl && !hasError);
  const canOpenLightbox = enableLightbox && showImage;
  const sizeClass = SIZE_CONTAINER_CLASSES[size];
  const iconClass = ICON_SIZE_CLASSES[size];

  return (
    <>
      <div
        onDoubleClick={
          canOpenLightbox
            ? (event) => {
                event.preventDefault();
                event.stopPropagation();
                setLightboxOpen(true);
              }
            : undefined
        }
        title={canOpenLightbox ? 'Double-click to view full image' : undefined}
        className={`relative flex items-center justify-center overflow-hidden ${sizeClass} ${
          showImage
            ? 'border border-[#e5ddd4] bg-[#faf7f4] dark:border-zinc-700 dark:bg-zinc-900'
            : 'border border-dashed border-[#dfd4c8] bg-[#faf7f4] text-gray-300 transition group-hover:border-[#cbbcae] dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-600'
        } ${canOpenLightbox ? 'cursor-zoom-in' : ''} ${className}`}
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

      {lightboxOpen && imageUrl && typeof document !== 'undefined' && createPortal(
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`${alt} full image`}
          className="fixed inset-0 z-[120] flex items-center justify-center bg-black/85 p-2 backdrop-blur-xs sm:p-4 md:p-6"
          onClick={(event) => {
            event.stopPropagation();
            setLightboxOpen(false);
          }}
        >
          <div
            className="flex max-h-[94vh] max-w-[96vw] flex-col items-center gap-2"
            onClick={(event) => event.stopPropagation()}
          >
            <img
              src={imageUrl}
              alt={alt}
              className={`${
                lightboxCaption ? 'max-h-[82vh]' : 'h-[86vh] sm:h-[90vh] lg:h-[94vh]'
              } max-w-[96vw] select-none rounded-lg object-contain shadow-2xl`}
            />
            {lightboxCaption ? (
              <div className="rounded-full border border-indigo-400/35 bg-zinc-900/90 px-3 py-1 text-[11px] font-semibold text-indigo-200 shadow-lg backdrop-blur-sm">
                {lightboxCaption}
              </div>
            ) : null}
          </div>
          <button
            type="button"
            onClick={(event) => {
              event.stopPropagation();
              setLightboxOpen(false);
            }}
            aria-label="Close full image"
            className="absolute right-3 top-3 flex h-9 w-9 items-center justify-center rounded-full bg-white/90 text-gray-900 shadow-lg transition hover:bg-white sm:right-5 sm:top-5 sm:h-10 sm:w-10 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>,
        document.body,
      )}
    </>
  );
};
