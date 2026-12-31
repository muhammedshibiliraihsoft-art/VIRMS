import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Pencil, X } from 'lucide-react';
import { phase5Mutation } from '../../api/phase5Api';
import { garageApi } from '../../api/garageApi';
import { VehicleImageUploadField } from './VehicleImageUploadField';

interface Props {
  companyId: string;
  userId: string;
  vehicle: {
    id: string;
    registration: string;
    model: string;
    image_url?: string | null;
  };
  activeJob?: {
    id: string;
    contact_name: string;
    contact_phone: string;
  } | null;
  onSaved: (updated: {
    registration: string;
    model: string;
    image_url: string | null;
    contact_name?: string;
    contact_phone?: string;
  }) => void;
  onClose: () => void;
}

/**
 * Modal to edit a Customer Vehicle's identity (registration, model, photo) via
 * `PATCH vehicle-management/vehicles/<id>/` and, when an active Garage Job exists,
 * its customer contact details via `PATCH garage/jobs/<job_id>/`.
 * Branch changes remain exclusively in `MoveVehicleBranchModal`.
 */
export const EditCustomerVehicleModal: React.FC<Props> = ({
  companyId,
  userId,
  vehicle,
  activeJob = null,
  onSaved,
  onClose,
}) => {
  const queryClient = useQueryClient();
  const [registration, setRegistration] = useState(vehicle.registration);
  const [model, setModel] = useState(vehicle.model);
  const [contactName, setContactName] = useState(activeJob?.contact_name ?? '');
  const [contactPhone, setContactPhone] = useState(activeJob?.contact_phone ?? '');
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [removeImage, setRemoveImage] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const cleanReg = registration.trim().toUpperCase();
      const cleanModel = model.trim();
      const cleanContactName = contactName.trim();
      const cleanContactPhone = contactPhone.trim();
      if (!cleanReg || !cleanModel) {
        throw new Error('Registration number and model are required.');
      }
      if (activeJob && !cleanContactName) {
        throw new Error('Customer name is required.');
      }
      const vehicleChanged =
        cleanReg !== vehicle.registration ||
        cleanModel !== vehicle.model ||
        Boolean(imageFile) ||
        removeImage;
      const contactChanged = Boolean(
        activeJob &&
          (cleanContactName !== activeJob.contact_name ||
            cleanContactPhone !== activeJob.contact_phone),
      );
      if (!vehicleChanged && !contactChanged) {
        return {
          registration: cleanReg,
          model: cleanModel,
          image_url: vehicle.image_url ?? null,
          ...(activeJob
            ? { contact_name: cleanContactName, contact_phone: cleanContactPhone }
            : {}),
        };
      }

      let nextReg = vehicle.registration;
      let nextModel = vehicle.model;
      let nextImage = vehicle.image_url ?? null;

      if (vehicleChanged) {
        let body: unknown;
        if (imageFile) {
          const formData = new FormData();
          formData.append('registration', cleanReg);
          formData.append('model', cleanModel);
          formData.append('image', imageFile);
          body = formData;
        } else {
          body = {
            registration: cleanReg,
            model: cleanModel,
            ...(removeImage ? { remove_image: true } : {}),
          };
        }
        const res = await phase5Mutation<{
          registration?: string;
          model?: string;
          image_url?: string | null;
        }>(
          companyId,
          userId,
          'vehicle-management',
          `vehicles/${encodeURIComponent(vehicle.id)}/`,
          body,
          'PATCH',
        );
        nextReg = res?.registration ?? cleanReg;
        nextModel = res?.model ?? cleanModel;
        nextImage =
          res && 'image_url' in res
            ? (res.image_url ?? null)
            : removeImage && !imageFile
              ? null
              : (vehicle.image_url ?? null);
      }

      let nextContactName = activeJob?.contact_name;
      let nextContactPhone = activeJob?.contact_phone;
      if (activeJob && contactChanged) {
        const jobRes = await garageApi.updateJob(companyId, userId, activeJob.id, {
          contact_name: cleanContactName,
          contact_phone: cleanContactPhone,
        });
        nextContactName = jobRes.contact_name;
        nextContactPhone = jobRes.contact_phone;
      }

      return {
        registration: nextReg,
        model: nextModel,
        image_url: nextImage,
        ...(activeJob
          ? {
              contact_name: nextContactName ?? cleanContactName,
              contact_phone: nextContactPhone ?? cleanContactPhone,
            }
          : {}),
      };
    },
    onSuccess: async (updated) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'vehicle-management'] }),
        queryClient.invalidateQueries({ queryKey: ['companies', userId, companyId, 'phase5'] }),
        queryClient.invalidateQueries({ queryKey: ['garage', userId, companyId] }),
      ]);
      onSaved(updated);
      onClose();
    },
    onError: (err) => {
      setError(err instanceof Error ? err.message : 'Could not update vehicle details.');
    },
  });

  return (
    <div
      className="fixed inset-0 z-[80] flex items-center justify-center bg-black/55 p-3 backdrop-blur-[1px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !saveMutation.isPending) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label="Edit Vehicle"
        className="w-full max-w-lg space-y-3 rounded-2xl border border-[#e2d8ce] bg-white p-5 shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
      >
        <div className="flex items-start justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-1.5 text-sm font-extrabold text-gray-950 dark:text-white">
              <Pencil className="h-4 w-4 text-[var(--theme-primary)]" />
              Edit Vehicle
            </h2>
            <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
              Update registration number, model, customer details, or photo. Use Move Branch to change branch.
            </p>
          </div>
          <button
            type="button"
            aria-label="Close edit vehicle dialog"
            disabled={saveMutation.isPending}
            onClick={onClose}
            className="rounded-lg p-1 text-gray-500 hover:bg-gray-100 dark:hover:bg-zinc-800 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form
          onSubmit={(event) => {
            event.preventDefault();
            setError(null);
            saveMutation.mutate();
          }}
          className="space-y-3 text-xs"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
              <span>Registration *</span>
              <input
                type="text"
                required
                maxLength={40}
                disabled={saveMutation.isPending}
                value={registration}
                onChange={(event) => {
                  setRegistration(event.target.value.toUpperCase());
                  setError(null);
                }}
                placeholder="KL10AB1234"
                className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs uppercase dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </label>

            <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
              <span>Model / description *</span>
              <input
                type="text"
                required
                maxLength={120}
                disabled={saveMutation.isPending}
                value={model}
                onChange={(event) => {
                  setModel(event.target.value);
                  setError(null);
                }}
                placeholder="e.g. Swift 2022"
                className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
              />
            </label>

            {activeJob && (
              <>
                <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
                  <span>Customer name *</span>
                  <input
                    type="text"
                    required
                    maxLength={160}
                    disabled={saveMutation.isPending}
                    value={contactName}
                    onChange={(event) => {
                      setContactName(event.target.value);
                      setError(null);
                    }}
                    placeholder="Customer name"
                    className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </label>

                <label className="flex flex-col gap-1 font-semibold text-gray-700 dark:text-gray-200">
                  <span>Customer phone</span>
                  <input
                    type="text"
                    maxLength={40}
                    disabled={saveMutation.isPending}
                    value={contactPhone}
                    onChange={(event) => {
                      setContactPhone(event.target.value);
                      setError(null);
                    }}
                    placeholder="Optional phone number"
                    className="h-9 rounded-lg border border-[#e2d8ce] bg-white px-2.5 text-xs dark:border-zinc-700 dark:bg-zinc-950 dark:text-white"
                  />
                </label>
              </>
            )}
          </div>

          <VehicleImageUploadField
            existingImageUrl={vehicle.image_url ?? null}
            value={imageFile}
            removeExisting={removeImage}
            onChange={(file, shouldRemove) => {
              setImageFile(file);
              setRemoveImage(Boolean(shouldRemove));
              setError(null);
            }}
            disabled={saveMutation.isPending}
          />

          {error && (
            <p
              role="alert"
              className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
            >
              {error}
            </p>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              disabled={saveMutation.isPending}
              onClick={onClose}
              className="h-8 rounded-lg border border-[#e2d8ce] px-3 font-semibold text-gray-700 dark:border-zinc-700 dark:text-gray-200 cursor-pointer"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saveMutation.isPending}
              className="h-8 rounded-lg bg-[#18181b] px-3.5 font-bold text-white disabled:opacity-40 dark:bg-white dark:text-black cursor-pointer"
            >
              {saveMutation.isPending ? 'Saving…' : 'Save Changes'}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
};
