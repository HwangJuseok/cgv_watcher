// 웹 푸시(VAPID) 구독. 아이폰은 홈 화면에 추가한 앱(standalone)에서만 지원된다(iOS 16.4+).
import { api } from './api'

export type PushSupport = 'ok' | 'ios-needs-install' | 'unsupported' | 'server-off'

export function isIos(): boolean {
  return /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)
}

export function isStandalone(): boolean {
  return window.matchMedia('(display-mode: standalone)').matches || (navigator as Navigator & { standalone?: boolean }).standalone === true
}

export function pushSupport(serverEnabled: boolean): PushSupport {
  if (!serverEnabled) return 'server-off'
  if (isIos() && !isStandalone()) return 'ios-needs-install'
  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) return 'unsupported'
  return 'ok'
}

function keyToBytes(base64url: string): Uint8Array<ArrayBuffer> {
  const pad = '='.repeat((4 - (base64url.length % 4)) % 4)
  const raw = atob((base64url + pad).replace(/-/g, '+').replace(/_/g, '/'))
  const out = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out
}

/** 알림 권한을 묻고 이 기기를 웹 푸시 채널로 등록한다. */
export async function subscribePush(publicKey: string): Promise<void> {
  const perm = await Notification.requestPermission()
  if (perm !== 'granted') throw new Error('알림 권한이 꺼져 있어요. 기기 설정에서 이 앱의 알림을 허용해 주세요.')
  const reg = await navigator.serviceWorker.ready
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyToBytes(publicKey) }))
  const json = sub.toJSON()
  await api('/channels', {
    method: 'POST',
    json: { kind: 'webpush', address: json.endpoint, config: json, label: isIos() ? '아이폰 웹 푸시' : '이 브라우저' },
  })
}

export function registerServiceWorker() {
  if ('serviceWorker' in navigator && import.meta.env.PROD) {
    window.addEventListener('load', () => void navigator.serviceWorker.register('/sw.js'))
  }
}
