// /api/v1 호출. 토큰은 이 기기의 localStorage에만 둔다(텔레그램 /link 코드로 받은 것).

const TOKEN_KEY = 'cgvw.token'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* 저장소를 못 쓰는 환경(사생활 보호 모드 등): 이번 화면에서만 유지 */
  }
}

let onUnauthorized: () => void = () => {}
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  let body = init.body
  if (init.json !== undefined) {
    headers.set('Content-Type', 'application/json')
    body = JSON.stringify(init.json)
  }
  let res: Response
  try {
    res = await fetch(`/api/v1${path}`, { ...init, headers, body })
  } catch {
    throw new ApiError(0, '서버에 연결할 수 없어요. 인터넷 연결이나 서버 상태를 확인해 주세요.')
  }
  if (res.status === 401 && token) {
    setToken(null)
    onUnauthorized()
  }
  if (!res.ok) {
    let msg = `요청을 처리하지 못했어요 (${res.status})`
    try {
      const j = await res.json()
      if (typeof j.detail === 'string') msg = j.detail
      else if (Array.isArray(j.detail) && j.detail[0]?.msg) msg = '입력값을 확인해 주세요.'
    } catch {
      /* 본문 없음 */
    }
    throw new ApiError(res.status, msg)
  }
  return (await res.json()) as T
}
