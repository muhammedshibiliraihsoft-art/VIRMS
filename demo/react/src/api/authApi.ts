import { requestApi } from './client';
import {
  AuthMe,
  BranchListItem,
  BranchPage,
  CompanyAccountsResponse,
  DismissPasswordResetRequestResponse,
  LoginResponse,
  PasswordResetRequestsResponse,
  ProvisionAccountInput,
  ProvisionAccountResponse,
  ResetAccountPasswordResponse,
  RevokeAccountSessionsResponse,
  SetAccountStatusResponse,
  parseAuthMe,
  parseBranchPage,
  parseCompanyAccounts,
  parsePasswordResetRequests,
} from './types';

export const authApi = {
  async me(signal?: AbortSignal): Promise<AuthMe> {
    return parseAuthMe(await requestApi<unknown>('auth/me/', { signal }));
  },
  async login(loginId: string, password: string): Promise<LoginResponse> {
    const value = await requestApi<unknown>('auth/login/', {
      method: 'POST',
      body: { login_id: loginId, password },
    });
    if (!value || typeof value !== 'object' || typeof (value as Record<string, unknown>).must_change_password !== 'boolean') {
      throw new Error('Invalid login response.');
    }
    const raw = value as Record<string, unknown>;
    const result: LoginResponse = { must_change_password: raw.must_change_password as boolean };
    if (raw.user !== undefined && raw.user !== null) {
      result.user = parseAuthMe(raw.user);
    }
    return result;
  },
  logout(): Promise<{ detail: string }> {
    return requestApi<{ detail: string }>('auth/logout/', { method: 'POST', body: {} });
  },
  changePassword(currentPassword: string, newPassword: string, confirmPassword: string): Promise<{ detail: string }> {
    return requestApi<{ detail: string }>('auth/password/change/', {
      method: 'POST',
      body: {
        current_password: currentPassword,
        new_password: newPassword,
        confirm_password: confirmPassword,
      },
    });
  },
  requestPasswordReset(loginId: string, note = ''): Promise<{ detail: string }> {
    return requestApi<{ detail: string }>('auth/password/reset-request/', {
      method: 'POST',
      body: { login_id: loginId, note },
    });
  },
  async listCompanyAccounts(signal?: AbortSignal): Promise<CompanyAccountsResponse> {
    return parseCompanyAccounts(await requestApi<unknown>('auth/accounts/', { signal }));
  },
  async provisionAccount(input: ProvisionAccountInput): Promise<ProvisionAccountResponse> {
    const value = await requestApi<unknown>('auth/accounts/provision/', {
      method: 'POST',
      body: input,
    });
    if (
      !value ||
      typeof value !== 'object' ||
      typeof (value as Record<string, unknown>).id !== 'string' ||
      typeof (value as Record<string, unknown>).temporary_password !== 'string'
    ) {
      throw new Error('Invalid provision response.');
    }
    return value as ProvisionAccountResponse;
  },
  async resetAccountPassword(userId: string, reason: string): Promise<ResetAccountPasswordResponse> {
    const value = await requestApi<unknown>(`auth/accounts/${encodeURIComponent(userId)}/reset/`, {
      method: 'POST',
      body: { reason },
    });
    if (
      !value ||
      typeof value !== 'object' ||
      typeof (value as Record<string, unknown>).temporary_password !== 'string'
    ) {
      throw new Error('Invalid reset response.');
    }
    return value as ResetAccountPasswordResponse;
  },
  async setAccountStatus(userId: string, isActive: boolean, reason: string): Promise<SetAccountStatusResponse> {
    const value = await requestApi<unknown>(`auth/accounts/${encodeURIComponent(userId)}/status/`, {
      method: 'POST',
      body: { is_active: isActive, reason },
    });
    if (
      !value ||
      typeof value !== 'object' ||
      typeof (value as Record<string, unknown>).is_active !== 'boolean'
    ) {
      throw new Error('Invalid account status response.');
    }
    return value as SetAccountStatusResponse;
  },
  async revokeAccountSessions(userId: string, reason: string): Promise<RevokeAccountSessionsResponse> {
    const value = await requestApi<unknown>(`auth/accounts/${encodeURIComponent(userId)}/revoke/`, {
      method: 'POST',
      body: { reason },
    });
    if (
      !value ||
      typeof value !== 'object' ||
      typeof (value as Record<string, unknown>).revoked !== 'boolean' ||
      typeof (value as Record<string, unknown>).auth_epoch !== 'number'
    ) {
      throw new Error('Invalid revoke sessions response.');
    }
    return value as RevokeAccountSessionsResponse;
  },
  async listPasswordResetRequests(signal?: AbortSignal): Promise<PasswordResetRequestsResponse> {
    return parsePasswordResetRequests(await requestApi<unknown>('auth/password/reset-requests/', { signal }));
  },
  async dismissPasswordResetRequest(requestId: string): Promise<DismissPasswordResetRequestResponse> {
    const value = await requestApi<unknown>(
      `auth/password/reset-requests/${encodeURIComponent(requestId)}/dismiss/`,
      { method: 'POST', body: {} }
    );
    if (
      !value ||
      typeof value !== 'object' ||
      typeof (value as Record<string, unknown>).id !== 'string' ||
      typeof (value as Record<string, unknown>).status !== 'string'
    ) {
      throw new Error('Invalid dismiss reset request response.');
    }
    return value as DismissPasswordResetRequestResponse;
  },
  async branches(companyId: string, page = 1, signal?: AbortSignal): Promise<BranchPage> {
    const query = new URLSearchParams({ page: String(page) });
    return parseBranchPage(
      await requestApi<unknown>(`tenants/${encodeURIComponent(companyId)}/branches/?${query.toString()}`, { signal })
    );
  },
  async createBranch(companyId: string, name: string): Promise<BranchListItem> {
    const value = await requestApi<unknown>(`tenants/${encodeURIComponent(companyId)}/branches/`, {
      method: 'POST',
      body: { name },
    });
    if (!value || typeof value !== 'object' || typeof (value as Record<string, unknown>).id !== 'string' || typeof (value as Record<string, unknown>).name !== 'string') {
      throw new Error('Invalid branch response.');
    }
    return value as BranchListItem;
  },
  async deleteBranch(companyId: string, branchId: string): Promise<void> {
    await requestApi<unknown>(
      `tenants/${encodeURIComponent(companyId)}/branches/${encodeURIComponent(branchId)}/`,
      { method: 'DELETE' }
    );
  },
  async phase5Branches(companyId: string, page = 1, signal?: AbortSignal): Promise<BranchPage> {
    const query = new URLSearchParams({ page: String(page) });
    return parseBranchPage(await requestApi<unknown>(`tenants/${encodeURIComponent(companyId)}/investment/branches/?${query.toString()}`, { signal }));
  },
  webauthnRegisterOptions(): Promise<Record<string, unknown>> {
    return requestApi<Record<string, unknown>>('auth/webauthn/register/options/', { method: 'POST', body: {} });
  },
  webauthnRegisterVerify(
    credential: Record<string, unknown>,
    deviceName?: string,
  ): Promise<{ registered: boolean; credential: { id: string; credential_id?: string; device_name: string; created_at: string } }> {
    return requestApi('auth/webauthn/register/verify/', {
      method: 'POST',
      body: { credential, device_name: deviceName || 'Biometric Passkey' },
    });
  },
  webauthnLoginOptions(loginId?: string, credentialId?: string): Promise<Record<string, unknown>> {
    const body: Record<string, string> = {};
    if (loginId) body.login_id = loginId;
    if (credentialId) body.credential_id = credentialId;
    return requestApi<Record<string, unknown>>('auth/webauthn/login/options/', {
      method: 'POST',
      body,
    });
  },
  webauthnLoginVerify(credential: Record<string, unknown>): Promise<LoginResponse> {
    return requestApi<LoginResponse>('auth/webauthn/login/verify/', {
      method: 'POST',
      body: { credential },
    });
  },
  webauthnListCredentials(): Promise<{
    credentials: Array<{ id: string; device_name: string; created_at: string; last_used_at: string | null }>;
  }> {
    return requestApi('auth/webauthn/credentials/');
  },
  webauthnDeleteCredential(credentialId: string): Promise<{ deleted: boolean }> {
    return requestApi(`auth/webauthn/credentials/${encodeURIComponent(credentialId)}/`, {
      method: 'DELETE',
    });
  },
};
