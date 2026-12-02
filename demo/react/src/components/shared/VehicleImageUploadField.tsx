import React, { useEffect, useId, useRef, useState } from 'react';
import { ImagePlus, Loader2, Trash2 } from 'lucide-react';
import { compressImageToWebp, formatFileSize, type CompressedImageResult } from '../../utils/imageCompression';
import { VehicleImageSlot } from './VehicleImageSlot';

export interface VehicleImageUploadFieldProps {
  existingImageUrl?: string | null;
  value: File | null;
  removeExisting?: boolean;
  onChange: (file: File | null, removeExisting?: boolean) => void;
  disabled?: boolean;
}

export const VehicleImageUploadField: React.FC<VehicleImageUploadFieldProps> = ({
  existingImageUrl,
  value,
  removeExisting = false,
  onChange,
  disabled = false,
}) => {
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [compressing, setCompressing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stats, setStats] = useState<Pick<CompressedImageResult, 'originalBytes' | 'compressedBytes' | 'format' | 'previewUrl'> | null>(null);

  useEffect(() => {
    return () => {
      if (stats?.previewUrl) {
        URL.revokeObjectURL(stats.previewUrl);
      }
    };
  }, [stats?.previewUrl]);

  useEffect(() => {
    if (!value && stats) {
      URL.revokeObjectURL(stats.previewUrl);
      setStats(null);
    }
  }, [value, stats]);

  const activePreviewUrl = stats?.previewUrl ?? (!removeExisting ? existingImageUrl ?? null : null);

  const handleFileSelect = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const rawFile = event.target.files?.[0];
    event.target.value = '';
    if (!rawFile) return;

    setError(null);
    setCompressing(true);
    try {
      const result = await compressImageToWebp(rawFile);
      if (stats?.previewUrl) {
        URL.revokeObjectURL(stats.previewUrl);
      }
      setStats({
        originalBytes: result.originalBytes,
        compressedBytes: result.compressedBytes,
        format: result.format,
        previewUrl: result.previewUrl,
      });
      onChange(result.file, false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to process image.');
    } finally {
      setCompressing(false);
    }
  };

  const handleClear = () => {
    if (stats?.previewUrl) {
      URL.revokeObjectURL(stats.previewUrl);
    }
    setStats(null);
    setError(null);
    if (inputRef.current) {
      inputRef.current.value = '';
    }
    onChange(null, Boolean(existingImageUrl));
  };

  return (
    <div className="mt-2.5 rounded-xl border border-[#e5ddd4] bg-[#fcfaf8] p-2.5 dark:border-zinc-800 dark:bg-zinc-950/60">
      <div className="flex items-center gap-3">
        <VehicleImageSlot
          imageUrl={activePreviewUrl}
          alt="Vehicle photo preview"
          size="thumbnail"
          interactive={false}
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-[11px] font-bold text-gray-800 dark:text-gray-200">
              Vehicle photo (optional · auto-WebP)
            </span>
            <div className="flex items-center gap-1.5">
              <label
                htmlFor={inputId}
                className={`inline-flex h-7 items-center gap-1.5 rounded-lg border border-[#dfd4c8] bg-white px-2.5 text-[11px] font-bold text-gray-800 shadow-2xs transition hover:bg-[#f7f2ec] dark:border-zinc-700 dark:bg-zinc-900 dark:text-gray-100 dark:hover:bg-zinc-800 ${
                  disabled || compressing ? 'pointer-events-none opacity-50' : 'cursor-pointer'
                }`}
              >
                {compressing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ImagePlus className="h-3.5 w-3.5" />}
                {compressing ? 'Compressing…' : activePreviewUrl ? 'Change' : 'Upload photo'}
              </label>
              {activePreviewUrl ? (
                <button
                  type="button"
                  disabled={disabled || compressing}
                  onClick={handleClear}
                  aria-label="Remove vehicle photo"
                  className="inline-flex h-7 items-center gap-1 rounded-lg border border-red-200 bg-white px-2 text-[11px] font-bold text-red-700 hover:bg-red-50 disabled:opacity-50 dark:border-red-900/60 dark:bg-zinc-900 dark:text-red-300"
                >
                  <Trash2 className="h-3 w-3" />
                  Remove
                </button>
              ) : null}
            </div>
          </div>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept="image/jpeg,image/png,image/webp,image/*"
            disabled={disabled || compressing}
            onChange={(event) => void handleFileSelect(event)}
            className="sr-only"
          />
          {stats ? (
            <p className="mt-1 text-[10px] font-semibold text-emerald-700 dark:text-emerald-300">
              Optimized {stats.format.toUpperCase()}: {formatFileSize(stats.originalBytes)} → {formatFileSize(stats.compressedBytes)}
            </p>
          ) : (
            <p className="mt-1 text-[10px] text-gray-500 dark:text-gray-400">
              Automatically resized and compressed to WebP before upload.
            </p>
          )}
          {error ? (
            <p role="alert" className="mt-1 text-[10px] font-semibold text-red-600 dark:text-red-400">
              {error}
            </p>
          ) : null}
        </div>
      </div>
    </div>
  );
};
