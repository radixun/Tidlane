import type { Attachment } from './WorkComposer';

export function newMessageId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
}

export async function attachmentKey(files: Attachment[]) {
  if (!crypto.subtle) return null;
  const bytes = new TextEncoder().encode(JSON.stringify(files.map(file => [file.name, file.type, file.data])));
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
}
