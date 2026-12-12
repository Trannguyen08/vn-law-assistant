/**
 * Quản lý xác thực Google OAuth + JWT Access Token (lưu trong RAM, tự động silent refresh qua HttpOnly cookie).
 * Chỉ hỗ trợ duy nhất hình thức đăng nhập bằng Google.
 */

export interface AuthUser {
  id: number
  email: string
  name: string
  avatar_url?: string | null
  role: string
}

export interface ChatSessionSummary {
  id: number
  title: string
  message_count: number
  created_at?: string | null
  updated_at?: string | null
}

export interface SavedChatMessage {
  id: number
  session_id: number
  role: 'user' | 'assistant'
  content: string
  citations: any[]
  key_badges: string[]
  match_terms: string[]
  mode?: string | null
  created_at?: string | null
}

export interface ChatSessionDetail {
  id: number
  title: string
  messages: SavedChatMessage[]
}

// Lưu Access Token ngắn hạn trong RAM (không lưu localStorage để chống XSS)
let inMemoryAccessToken: string | null = null
let refreshInFlight: Promise<AuthUser | null> | null = null

export function getAccessToken(): string | null {
  return inMemoryAccessToken
}

export function clearAccessToken(): void {
  inMemoryAccessToken = null
}

/** Chuyển hướng sang Google OAuth (phương thức đăng nhập duy nhất). */
export function startGoogleLogin(): void {
  window.location.href = '/api/auth/google/login'
}

/** Làm mới Access Token bằng HttpOnly refresh_token cookie (có khóa chống gọi trùng). */
export async function refreshAuthSession(): Promise<AuthUser | null> {
  if (refreshInFlight) return refreshInFlight
  refreshInFlight = (async () => {
    try {
      const resp = await fetch('/api/auth/refresh', {
        method: 'POST',
        credentials: 'include',
      })
      if (!resp.ok) {
        inMemoryAccessToken = null
        return null
      }
      const data = await resp.json()
      inMemoryAccessToken = data.access_token || null
      return (data.user as AuthUser) || null
    } catch {
      inMemoryAccessToken = null
      return null
    } finally {
      refreshInFlight = null
    }
  })()
  return refreshInFlight
}

/** Đăng xuất: thu hồi refresh token phía server & xóa access token trong RAM. */
export async function logoutUser(): Promise<void> {
  try {
    await fetch('/api/auth/logout', {
      method: 'POST',
      credentials: 'include',
    })
  } finally {
    inMemoryAccessToken = null
  }
}

/** Gọi API có tự động gắn Bearer JWT và tự refresh 1 lần nếu Access Token vừa hết hạn (401). */
export async function authFetch(input: string, init: RequestInit = {}): Promise<Response> {
  const buildHeaders = (token: string | null) => {
    const h = new Headers(init.headers || {})
    if (token) {
      h.set('Authorization', `Bearer ${token}`)
    }
    return h
  }

  let resp = await fetch(input, {
    ...init,
    credentials: 'include',
    headers: buildHeaders(inMemoryAccessToken),
  })

  if (resp.status === 401 && inMemoryAccessToken) {
    const refreshedUser = await refreshAuthSession()
    if (refreshedUser && inMemoryAccessToken) {
      resp = await fetch(input, {
        ...init,
        credentials: 'include',
        headers: buildHeaders(inMemoryAccessToken),
      })
    }
  }
  return resp
}

export async function listChatSessions(): Promise<ChatSessionSummary[]> {
  const resp = await authFetch('/api/chat/sessions')
  if (!resp.ok) return []
  return resp.json()
}

export async function getChatSession(sessionId: number): Promise<ChatSessionDetail | null> {
  const resp = await authFetch(`/api/chat/sessions/${sessionId}`)
  if (!resp.ok) return null
  return resp.json()
}

export async function deleteChatSession(sessionId: number): Promise<boolean> {
  const resp = await authFetch(`/api/chat/sessions/${sessionId}`, { method: 'DELETE' })
  return resp.ok
}
