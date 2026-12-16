import { apiClient } from './apiClient';

/**
 * A link to a private file (licence, verification document, uploaded resource).
 * It works for a few minutes only: ask for a new one each time the file is opened.
 * Mirrors backend/app/schemas/files.py.
 */
export interface PrivateLink {
  url: string;
  expires_at: string;
  file_name: string;
  content_type: string;
}

/** Local storage gives a path on the backend, S3 storage a full address. */
export function privateLinkUrl(url: string): string {
  return new URL(url, apiClient.defaults.baseURL).toString();
}

function followLink(url: string, newTab: boolean): void {
  const link = document.createElement('a');
  link.href = url;
  if (newTab) {
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
  }
  document.body.appendChild(link);
  link.click();
  link.remove();
}

/**
 * Open a private file in a new tab. The tab opens before the link is requested,
 * so the browser doesn't block it as a pop-up.
 */
export async function openPrivateFile(load: () => Promise<PrivateLink>): Promise<void> {
  const tab = window.open('', '_blank');
  try {
    const url = privateLinkUrl((await load()).url);
    if (tab) {
      tab.opener = null;
      tab.location.href = url;
    } else {
      followLink(url, true);
    }
  } catch (error) {
    tab?.close();
    throw error;
  }
}

/** Download a file from a link made for downloading: the page the user is on stays open. */
export function downloadPrivateFile(url: string): void {
  followLink(privateLinkUrl(url), false);
}
