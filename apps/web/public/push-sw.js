self.addEventListener('push', event => {
  const payload = event.data ? event.data.json() : {};
  event.waitUntil(self.registration.showNotification(payload.title || 'FareWander', {
    body: payload.body || 'A saved dream trip has a new demo match.',
    icon: '/icon.svg', tag: 'farewander-demo-match', renotify: false,
    data: { url: '/wishes' },
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(clients.openWindow(event.notification.data?.url || '/wishes'));
});
