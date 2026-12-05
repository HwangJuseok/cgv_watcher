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
      data: { url: d.url || '/' },
      tag: d.url || undefined,
    }),
  )
})

// 알림을 누르면 예매 링크(없으면 앱)를 연다
self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = (e.notification.data && e.notification.data.url) || '/'
  e.waitUntil(self.clients.openWindow(url))
})
