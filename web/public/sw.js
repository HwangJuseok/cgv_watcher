// 서비스 워커: 웹 푸시 수신과 알림 누르기만 처리한다. 화면 데이터는 캐시하지 않는다(항상 최신 상태가 중요).
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

self.addEventListener('push', (e) => {
  let d = {}
  try {
    d = e.data ? e.data.json() : {}
  } catch {
    d = { title: '특별관 알림', body: e.data ? e.data.text() : '' }
  }
  e.waitUntil(
    self.registration.showNotification(d.title || '특별관 알림', {
      body: d.body || '',
      icon: '/icons/icon-192.png',
      badge: '/icons/icon-192.png',
      data: { url: d.url || '/open' },
    }),
  )
})

// 알림을 누르면 앱의 '지금 열린 회차'(/open)를 연다. 이미 열린 앱 창이 있으면 그 창으로 옮겨 간다.
// CGV 예매는 그 화면의 'CGV에서 예매'로 넘어간다.
self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const target = new URL((e.notification.data && e.notification.data.url) || '/open', self.location.origin)
  e.waitUntil(
    (async () => {
      const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const same = wins.find((w) => new URL(w.url).origin === target.origin)
      if (same) {
        await same.focus()
        if ('navigate' in same) return same.navigate(target.href)
        return undefined
      }
      return self.clients.openWindow(target.href)
    })(),
  )
})
