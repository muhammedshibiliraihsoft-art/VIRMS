import { authApi } from '../api/authApi';

export function isWebAuthnSupported(): boolean {
  return (
    typeof window !== 'undefined' &&
    'PublicKeyCredential' in window &&
    typeof navigator !== 'undefined' &&
    Boolean(navigator.credentials)
  );
}

function base64UrlToBuffer(value: string): ArrayBuffer {
  const padding = '='.repeat((4 - (value.length % 4)) % 4);
  const base64 = (value + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = window.atob(base64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) {
    bytes[i] = raw.charCodeAt(i);
  }
  return bytes.buffer;
}

function bufferToBase64Url(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window.btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

type RawCredentialDescriptor = {
  id: string;
  type: PublicKeyCredentialType;
  transports?: AuthenticatorTransport[];
};

export async function registerPasskey(deviceName?: string) {
  if (!isWebAuthnSupported()) {
    throw new Error('Fingerprint / Face ID is not supported in this browser.');
  }
  const options = await authApi.webauthnRegisterOptions();
  const publicKey: PublicKeyCredentialCreationOptions = {
    ...(options as unknown as PublicKeyCredentialCreationOptions),
    challenge: base64UrlToBuffer(options.challenge as string),
    user: {
      ...(options.user as PublicKeyCredentialUserEntity & { id: string }),
      id: base64UrlToBuffer((options.user as { id: string }).id),
    },
    excludeCredentials: Array.isArray(options.excludeCredentials)
      ? (options.excludeCredentials as RawCredentialDescriptor[]).map((c) => ({
          ...c,
          id: base64UrlToBuffer(c.id),
        }))
      : [],
  };

  const credential = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential | null;
  if (!credential) {
    throw new Error('Biometric registration was cancelled.');
  }
  const response = credential.response as AuthenticatorAttestationResponse & {
    getTransports?: () => string[];
  };
  const payload = {
    id: credential.id,
    rawId: bufferToBase64Url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? undefined,
    response: {
      attestationObject: bufferToBase64Url(response.attestationObject),
      clientDataJSON: bufferToBase64Url(response.clientDataJSON),
      transports: typeof response.getTransports === 'function' ? response.getTransports() : [],
    },
  };
  return authApi.webauthnRegisterVerify(payload, deviceName);
}

export async function authenticateWithPasskey(loginId?: string) {
  if (!isWebAuthnSupported()) {
    throw new Error('Fingerprint / Face ID is not supported in this browser.');
  }
  const options = await authApi.webauthnLoginOptions(loginId);
  const publicKey: PublicKeyCredentialRequestOptions = {
    ...(options as unknown as PublicKeyCredentialRequestOptions),
    challenge: base64UrlToBuffer(options.challenge as string),
    allowCredentials: Array.isArray(options.allowCredentials)
      ? (options.allowCredentials as RawCredentialDescriptor[]).map((c) => ({
          ...c,
          id: base64UrlToBuffer(c.id),
        }))
      : undefined,
  };

  const credential = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential | null;
  if (!credential) {
    throw new Error('Biometric sign-in was cancelled.');
  }
  const response = credential.response as AuthenticatorAssertionResponse;
  const payload = {
    id: credential.id,
    rawId: bufferToBase64Url(credential.rawId),
    type: credential.type,
    authenticatorAttachment: credential.authenticatorAttachment ?? undefined,
    response: {
      authenticatorData: bufferToBase64Url(response.authenticatorData),
      clientDataJSON: bufferToBase64Url(response.clientDataJSON),
      signature: bufferToBase64Url(response.signature),
      userHandle: response.userHandle ? bufferToBase64Url(response.userHandle) : null,
    },
  };
  return authApi.webauthnLoginVerify(payload);
}
