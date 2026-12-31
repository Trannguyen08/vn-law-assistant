export const ADMIN_TOKEN_KEY = 'legalvn_admin_token'

export function getAdminToken(): string {
  const stored = localStorage.getItem(ADMIN_TOKEN_KEY)
  if (stored && stored.trim()) return stored.trim()
  // Chỉ dùng token mặc định khi chạy dev server cục bộ; production build yêu cầu Admin tự nhập token thật
  return import.meta.env.DEV ? 'admin123' : ''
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
    const tok = getAdminToken()
    if (!tok) {
      throw new Error('Chưa nhập Admin Token. Vui lòng bấm "Admin Token (Auth)" ở góc trái dưới.')
    }
    headers['X-Admin-Token'] = tok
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

/** Tải file export qua Header X-Admin-Token (không lộ token trên query string URL / access log). */
export async function downloadExportFile(exportId: number, filename?: string): Promise<void> {
  const tok = getAdminToken()
  if (!tok) {
    throw new Error('Chưa nhập Admin Token.')
  }
  const res = await fetch(`/api/exports/${exportId}/download`, {
    headers: { 'X-Admin-Token': tok },
  })
  if (!res.ok) {
    throw new Error(`Không thể tải file (HTTP ${res.status})`)
  }
  const blob = await res.blob()
  const blobUrl = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = blobUrl
  a.download = filename || `legalvn_export_${exportId}`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(blobUrl), 5000)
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
  ngay_ban_hanh?: string | null
  ngay_hieu_luc?: string | null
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
