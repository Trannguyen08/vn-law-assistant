export const ADMIN_TOKEN_KEY = 'legalvn_admin_token'

export function getAdminToken(): string {
  return localStorage.getItem(ADMIN_TOKEN_KEY) || 'admin123'
}

export function setAdminToken(token: string) {
  localStorage.setItem(ADMIN_TOKEN_KEY, token)
}

export async function apiFetch<T = any>(
  url: string,
  options: RequestInit = {},
  requireAuth = true,
): Promise<T> {
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string>),
  }
  if (options.body && !(options.body instanceof FormData)) {
    headers['Content-Type'] = headers['Content-Type'] || 'application/json'
  }
  if (requireAuth) {
    headers['X-Admin-Token'] = getAdminToken()
  }

  const res = await fetch(url, { ...options, headers })
  if (!res.ok) {
    let msg = `Lỗi HTTP ${res.status}`
    try {
      const data = await res.json()
      msg = data.detail || msg
    } catch {
      // ignore
    }
    throw new Error(msg)
  }
  return res.json()
}

export function downloadExportUrl(exportId: number): string {
  return `/api/exports/${exportId}/download?token=${encodeURIComponent(getAdminToken())}`
}

export function jobStreamUrl(jobId: number): string {
  return `/api/jobs/${jobId}/stream?token=${encodeURIComponent(getAdminToken())}`
}

export interface Citation {
  chunk_id: number
  document_id: number
  document_name: string
  so_hieu?: string
  co_quan_ban_hanh?: string
  dieu_so?: string
  citation: string
  url: string
  snippet: string
  key_excerpt?: string
  match_terms?: string[]
  score: number
}

export interface RelatedLegalDocument {
  relation_id: number
  document_id?: number | null
  so_hieu: string
  ten: string
  relation_type: 'guides' | 'amends' | 'replaces' | 'references' | string
  direction: 'incoming' | 'outgoing'
  relation_label: string
  anchor_so_hieu: string
  note?: string | null
  is_in_database: boolean
}
