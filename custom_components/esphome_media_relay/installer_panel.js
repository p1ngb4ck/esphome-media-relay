const STYLE = `
  :host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); }
  header { display: flex; align-items: center; gap: 8px; min-height: 56px; padding: 0 16px; font-size: 20px;
    background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); }
  main { max-width: 600px; margin: 24px auto; padding: 24px; border-radius: 12px; line-height: 1.5;
    background: var(--card-background-color); border: 1px solid var(--divider-color); }
  p { margin: 0 0 16px; }
  p:last-child { margin: 0; }
  a { color: var(--primary-color); }
  a.open { display: inline-block; padding: 10px 20px; border-radius: 8px; text-decoration: none; font-weight: 500;
    background: var(--primary-color); color: var(--text-primary-color, #fff); }
`;

class P4nosInstallerPanel extends HTMLElement {
  set hass(hass) {
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
  }
  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }
  set panel(panel) {
    this._config = panel.config;
    if (this.isConnected) this._show();
  }
  connectedCallback() {
    if (this._config) this._show();
  }
  _show() {
    const root = this.shadowRoot || this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = STYLE;
    const header = document.createElement("header");
    this._menu = document.createElement("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    header.append(this._menu, "P4NOS installer");
    const main = document.createElement("main");
    const text = (...parts) => {
      const p = document.createElement("p");
      p.append(...parts);
      main.append(p);
    };
    const link = (href, label, cls = "") => {
      const a = document.createElement("a");
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener";
      a.className = cls;
      a.textContent = label;
      return a;
    };
    text("Installs P4NOS on an ESP32-P4 board that is connected by USB to the computer you are sitting at.");
    if (!window.isSecureContext) {
      text("It cannot run from here: Home Assistant is open over plain HTTP, and browsers let a page use a USB port only over HTTPS or on localhost.");
      text("Use the same installer on the P4NOS website: ", link(this._config.site, this._config.site));
    } else if (!("serial" in navigator)) {
      text("This browser cannot use a serial port (Web Serial). Open Home Assistant in Chrome or Edge on a desktop computer.");
    } else {
      text("The installer opens in a new tab.");
      text(link(this._config.page, "Open the installer", "open"));
    }
    root.replaceChildren(style, header, main);
  }
}

if (!customElements.get("p4nos-installer-panel")) customElements.define("p4nos-installer-panel", P4nosInstallerPanel);
