() => {
  const app = window.Telegram?.WebApp;
  if (!app || (!app.initData && (!app.platform || app.platform === 'unknown'))) return;

  const root = document.documentElement;
  const syncTheme = () => {
    root.dataset.telegramTheme = app.colorScheme === 'dark' ? 'dark' : 'light';
  };
  const syncViewport = () => {
    for (const side of ['top', 'right', 'bottom', 'left']) {
      const safe = app.safeAreaInset?.[side] ?? 0;
      const content = app.contentSafeAreaInset?.[side] ?? 0;
      root.style.setProperty(`--app-inset-${side}`, `${safe + content}px`);
    }
    root.toggleAttribute('data-telegram-can-fullscreen', Boolean(
      !app.isFullscreen && app.isVersionAtLeast('8.0') && typeof app.requestFullscreen === 'function'
    ));
  };

  root.toggleAttribute('data-telegram-signed-in', Boolean(app.initData));
  syncTheme();
  syncViewport();
  app.onEvent('themeChanged', syncTheme);
  app.onEvent('safeAreaChanged', syncViewport);
  app.onEvent('contentSafeAreaChanged', syncViewport);
  app.onEvent('fullscreenChanged', syncViewport);
  app.setHeaderColor('bg_color');
  app.setBackgroundColor('bg_color');
  app.ready();
}
