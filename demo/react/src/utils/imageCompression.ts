export interface CompressImageOptions {
  maxDimension?: number;
  quality?: number;
  maxRawBytes?: number;
}

export interface CompressedImageResult {
  file: File;
  previewUrl: string;
  originalBytes: number;
  compressedBytes: number;
  width: number;
  height: number;
  format: 'webp' | 'jpeg' | 'original';
}

const DEFAULT_MAX_DIMENSION = 1600;
const DEFAULT_QUALITY = 0.84;
const DEFAULT_MAX_RAW_BYTES = 15 * 1024 * 1024;
export const MAX_BACKEND_IMAGE_BYTES = 5 * 1024 * 1024;
const BACKEND_SUPPORTED_EXTENSIONS = /\.(jpe?g|png|webp)$/i;
const BACKEND_SUPPORTED_MIMES = new Set(['image/jpeg', 'image/jpg', 'image/png', 'image/webp']);

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

async function decodeImageDimensions(
  file: File,
): Promise<{ width: number; height: number; draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void; cleanup: () => void }> {
  if (typeof createImageBitmap === 'function') {
    try {
      const bitmap = await createImageBitmap(file);
      return {
        width: bitmap.width,
        height: bitmap.height,
        draw: (ctx, w, h) => ctx.drawImage(bitmap, 0, 0, w, h),
        cleanup: () => bitmap.close(),
      };
    } catch {
      // Fall back to HTMLImageElement decoding if createImageBitmap rejects this format.
    }
  }

  const objectUrl = URL.createObjectURL(file);
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const el = new Image();
      el.onload = () => resolve(el);
      el.onerror = () => reject(new Error('Could not decode the selected image file.'));
      el.src = objectUrl;
    });
    return {
      width: img.naturalWidth || img.width,
      height: img.naturalHeight || img.height,
      draw: (ctx, w, h) => ctx.drawImage(img, 0, 0, w, h),
      cleanup: () => URL.revokeObjectURL(objectUrl),
    };
  } catch (err) {
    URL.revokeObjectURL(objectUrl);
    throw err;
  }
}

function canvasToBlob(canvas: HTMLCanvasElement, mimeType: string, quality: number): Promise<Blob | null> {
  return new Promise((resolve) => {
    canvas.toBlob((blob) => resolve(blob), mimeType, quality);
  });
}

function replaceExtension(filename: string, ext: string): string {
  const base = filename.replace(/\.[^/.]+$/, '').trim() || 'vehicle-photo';
  return `${base}.${ext}`;
}

export async function compressImageToWebp(
  file: File,
  options: CompressImageOptions = {},
): Promise<CompressedImageResult> {
  const hasImageExtension = /\.(jpe?g|png|webp|gif|bmp|avif|heic|heif)$/i.test(file.name);
  const isImageMime = Boolean(file.type && file.type.startsWith('image/'));
  if (!isImageMime && !(file.type === '' && hasImageExtension)) {
    throw new Error('Please select a valid image file (JPG, PNG, or WebP).');
  }
  const maxRawBytes = options.maxRawBytes ?? DEFAULT_MAX_RAW_BYTES;
  if (file.size > maxRawBytes) {
    throw new Error(`Image is too large (${formatFileSize(file.size)}). Maximum allowed size is ${formatFileSize(maxRawBytes)}.`);
  }

  const maxDimension = options.maxDimension ?? DEFAULT_MAX_DIMENSION;
  const quality = options.quality ?? DEFAULT_QUALITY;

  const decoded = await decodeImageDimensions(file);
  try {
    const srcW = Math.max(1, decoded.width);
    const srcH = Math.max(1, decoded.height);
    const scale = Math.min(1, maxDimension / Math.max(srcW, srcH));
    const targetW = Math.max(1, Math.round(srcW * scale));
    const targetH = Math.max(1, Math.round(srcH * scale));

    const canvas = document.createElement('canvas');
    canvas.width = targetW;
    canvas.height = targetH;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      throw new Error('Browser canvas context is unavailable for image compression.');
    }
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    decoded.draw(ctx, targetW, targetH);

    let blob = await canvasToBlob(canvas, 'image/webp', quality);
    let format: CompressedImageResult['format'] = 'webp';

    if (!blob || blob.type !== 'image/webp') {
      blob = await canvasToBlob(canvas, 'image/jpeg', quality);
      format = 'jpeg';
    }

    if (!blob) {
      const extAllowed = BACKEND_SUPPORTED_EXTENSIONS.test(file.name);
      const mimeAllowed = !file.type || BACKEND_SUPPORTED_MIMES.has(file.type.toLowerCase());
      if (!extAllowed || !mimeAllowed) {
        throw new Error('Could not convert this image format. Please choose a JPG, PNG, or WebP file.');
      }
      if (file.size > MAX_BACKEND_IMAGE_BYTES) {
        throw new Error(`Image could not be compressed under ${formatFileSize(MAX_BACKEND_IMAGE_BYTES)}. Please choose a smaller photo.`);
      }
      return {
        file,
        previewUrl: URL.createObjectURL(file),
        originalBytes: file.size,
        compressedBytes: file.size,
        width: targetW,
        height: targetH,
        format: 'original',
      };
    }

    if (blob.size > MAX_BACKEND_IMAGE_BYTES) {
      throw new Error(`Compressed image (${formatFileSize(blob.size)}) exceeds the ${formatFileSize(MAX_BACKEND_IMAGE_BYTES)} limit. Please choose a smaller photo.`);
    }

    const ext = format === 'webp' ? 'webp' : 'jpg';
    const mimeType = format === 'webp' ? 'image/webp' : 'image/jpeg';
    const compressedFile = new File([blob], replaceExtension(file.name, ext), {
      type: mimeType,
      lastModified: Date.now(),
    });

    return {
      file: compressedFile,
      previewUrl: URL.createObjectURL(compressedFile),
      originalBytes: file.size,
      compressedBytes: compressedFile.size,
      width: targetW,
      height: targetH,
      format,
    };
  } finally {
    decoded.cleanup();
  }
}
