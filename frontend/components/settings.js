/* Settings delegate (now integrated inside Sync & Settings for low cognitive load) */

window.SettingsView = (() => {
  async function render(container) {
    return window.UpdatesView.render(container);
  }
  return { render };
})();
