// Every browser gets this file as it is, and Home Assistant still supports some from
// 2018: use no newer syntax, and newer CSS only where the card works without it.

const TYPE = "coreelec-remote";
// Each key has the name of its entity; the ones for the volume have that of an action.
const ROWS = [
  ["back", "up", "home"],
  ["left", "select", "right"],
  ["menu", "down", "info"],
  ["volume_down", "volume_mute", "volume_up"],
];
const VOLUME = {
  volume_down: "mdi:volume-minus",
  volume_mute: "mdi:volume-off",
  volume_up: "mdi:volume-plus",
};

// In milliseconds. A TV takes two steps of the volume for one long press only if they
// are less than 250 apart.
const HOLD = 500;
const REPEAT = 150;
const SAME_PRESS = 500;

const STYLE = `
  ha-card {
    direction: ltr;
    display: grid;
    grid-gap: 8px;
    padding: 12px;
    -webkit-touch-callout: none;
    -webkit-user-select: none;
    user-select: none;
  }
  .row {
    display: grid;
    grid-auto-columns: 1fr;
    grid-auto-flow: column;
    grid-gap: 8px;
  }
  button {
    --mdc-icon-size: 28px;
    -webkit-tap-highlight-color: transparent;
    background: var(--secondary-background-color);
    border: 0;
    border-radius: 12px;
    color: var(--primary-text-color);
    cursor: pointer;
    height: 64px;
    margin: 0;
    padding: 0;
    touch-action: manipulation;
    transition: background-color 0.2s;
  }
  button[aria-pressed="true"] {
    color: var(--primary-color);
  }
  button.pressed {
    background: var(--primary-color);
    color: var(--text-primary-color);
    transition: none;
  }
  button:focus-visible {
    outline: 2px solid var(--primary-color);
    outline-offset: 2px;
  }
  button:disabled {
    color: var(--disabled-text-color);
    cursor: default;
  }
  /* A finger belongs to what it touches first, and only the key itself lets it go. */
  button > * {
    pointer-events: none;
  }
`;

const pause = (time) => new Promise((resolve) => setTimeout(resolve, time));

const isMuted = (state) =>
  Boolean(state && state.attributes.is_volume_muted);

const isPlayer = (hass, id) => {
  const entity = hass.entities[id];
  return (
    Boolean(entity) &&
    entity.platform === "coreelec" &&
    id.startsWith("media_player.")
  );
};

class CoreElecRemote extends HTMLElement {
  static getStubConfig(hass) {
    const ids = Object.keys(hass.entities);
    return { entity: ids.find((id) => isPlayer(hass, id)) || "" };
  }

  static getConfigForm() {
    const filter = { integration: "coreelec", domain: "media_player" };
    return {
      schema: [
        { name: "entity", required: true, selector: { entity: { filter } } },
      ],
    };
  }

  constructor() {
    super();
    this._ids = {};
    this._press = null;
    this._released = -Infinity;
    this._keys = {};
    const style = document.createElement("style");
    style.textContent = STYLE;
    this._warning = document.createElement("hui-warning");
    this._card = document.createElement("ha-card");
    for (const names of ROWS) {
      const row = document.createElement("div");
      row.className = "row";
      for (const name of names) {
        this._keys[name] = this._createKey(name);
        row.append(this._keys[name]);
      }
      this._card.append(row);
    }
    this.attachShadow({ mode: "open" }).append(style, this._warning, this._card);
    this._stop = this._stop.bind(this);
  }

  connectedCallback() {
    window.addEventListener("blur", this._stop);
    document.addEventListener("visibilitychange", this._stop);
  }

  disconnectedCallback() {
    this._stop();
    window.removeEventListener("blur", this._stop);
    document.removeEventListener("visibilitychange", this._stop);
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error("Set entity to the media player of the box");
    }
    this._config = config;
    this._findKeys();
    this._show();
  }

  set hass(hass) {
    const isSame = this._hass && this._hass.entities === hass.entities;
    this._hass = hass;
    if (!isSame) {
      this._findKeys();
    }
    this._show();
  }

  getCardSize() {
    return 6;
  }

  _createKey(name) {
    const key = document.createElement("button");
    key.type = "button";
    key.append(document.createElement("ha-state-icon"));

    key.addEventListener("pointerdown", (event) => {
      if (!event.isPrimary || event.button !== 0) {
        return;
      }
      if (key.hasPointerCapture(event.pointerId)) {
        key.releasePointerCapture(event.pointerId);
      }
      this._start(name);
    });
    key.addEventListener("pointerup", (event) => {
      if (event.isPrimary) {
        this._end(name);
      }
    });
    // A key that had the focus loses it just after another one was touched.
    for (const type of ["pointerleave", "pointercancel", "blur"]) {
      key.addEventListener(type, (event) => {
        const isMine = this._press && this._press.name === name;
        if (isMine && event.isPrimary !== false) {
          this._stop();
        }
      });
    }
    // The page must not scroll under a finger that holds a key.
    key.addEventListener(
      "touchmove",
      (event) => {
        if (this._press && this._press.isHeld) {
          event.preventDefault();
        }
      },
      { passive: false },
    );
    key.addEventListener("contextmenu", (event) => event.preventDefault());

    key.addEventListener("keydown", (event) => {
      const isPress = event.key === "Enter" || event.key === " ";
      if (isPress) {
        event.preventDefault();
      }
      // A Mac does not tell when a key is released while Command is down.
      if (event.metaKey) {
        this._stop();
      } else if (isPress && !event.repeat) {
        this._start(name);
      }
    });
    key.addEventListener("keyup", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        this._end(name);
      }
    });

    // Only a screen reader, or a browser from before 2019, sends a click alone.
    key.addEventListener("click", () => {
      if (performance.now() - this._released > SAME_PRESS) {
        this._tap(name);
      }
    });
    return key;
  }

  _findKeys() {
    if (!this._hass || !this._config) {
      return;
    }
    const entities = this._hass.entities;
    const given = this._config.entity;
    const box = (entities[given] || {}).device_id;
    this._ids = {};
    for (const id of Object.keys(entities)) {
      const entity = entities[id];
      if (
        id.startsWith("button.") &&
        entity.platform === "coreelec" &&
        entity.device_id === box
      ) {
        this._ids[entity.translation_key] = id;
      }
    }
    if (isPlayer(this._hass, given)) {
      for (const name of Object.keys(VOLUME)) {
        this._ids[name] = given;
      }
    }
  }

  _show() {
    if (!this._hass || !this._config) {
      return;
    }
    const { states, entities, localize } = this._hass;
    const given = states[this._config.entity];
    this._card.style.display = given ? "" : "none";
    this._warning.style.display = given ? "none" : "";
    if (!given) {
      this._warning.textContent = localize("ui.card.common.entity_not_found");
    }
    const isOff =
      !given || given.state === "off" || given.state === "unavailable";
    if (isOff) {
      this._stop();
    }
    for (const name of Object.keys(this._keys)) {
      const key = this._keys[name];
      const icon = key.firstChild;
      const id = this._ids[name];
      if (VOLUME[name]) {
        icon.icon = VOLUME[name];
        key.title = localize(`ui.card.media_player.media_${name}`);
      } else if (id) {
        icon.stateObj = states[id];
        key.title = entities[id].name;
      }
      // The place of a key whose entity the user disabled stays empty.
      key.style.visibility = id ? "" : "hidden";
      key.disabled = isOff;
    }
    const mute = this._keys.volume_mute;
    mute.setAttribute("aria-pressed", isMuted(given));
    mute.parentNode.style.display = this._ids.volume_mute ? "" : "none";
  }

  _start(name) {
    this._stop();
    // Some browsers give a touch to a disabled button too.
    if (this._keys[name].disabled) {
      return;
    }
    const press = { name, isHeld: false };
    press.timer = setTimeout(() => this._hold(press), HOLD);
    this._press = press;
    this._keys[name].classList.add("pressed");
  }

  _stop() {
    if (this._press) {
      clearTimeout(this._press.timer);
      this._keys[this._press.name].classList.remove("pressed");
      this._press = null;
    }
  }

  // Only the release tells a tap from a hold, which can mean something else in Kodi.
  _end(name) {
    const press = this._press;
    this._stop();
    this._released = performance.now();
    if (press && press.name === name && !press.isHeld) {
      this._tap(name);
    }
  }

  async _tap(name) {
    this._vibrate();
    try {
      await this._send(name);
    } catch (err) {
      // Home Assistant shows the error itself, see callService there.
    }
  }

  async _hold(press) {
    press.isHeld = true;
    this._vibrate();
    try {
      const first = VOLUME[press.name]
        ? this._send(press.name).then(() => press.name !== "volume_mute")
        : this._sendHold(press.name);
      const [isRepeated] = await Promise.all([first, pause(REPEAT)]);
      while (isRepeated && this._press === press) {
        await Promise.all([this._send(press.name), pause(REPEAT)]);
      }
    } catch (err) {
      // Home Assistant shows the error itself, see callService there.
      if (this._press === press) {
        this._stop();
      }
    }
  }

  _send(name) {
    const entity_id = this._ids[name];
    const [domain, service] = VOLUME[name]
      ? ["media_player", name]
      : ["button", "press"];
    const data =
      name === "volume_mute"
        ? { is_volume_muted: !isMuted(this._hass.states[entity_id]) }
        : {};
    return this._hass.callService(domain, service, data, { entity_id });
  }

  // Only the box knows if Kodi has a long press for the key in the window that is open.
  async _sendHold(name) {
    const entity_id = this._ids[name];
    const answer = await this._hass.callService(
      "coreelec",
      "hold_key",
      {},
      { entity_id },
      true,
      true,
    );
    return answer.response[entity_id].repeat;
  }

  _vibrate() {
    const options = { detail: "light", bubbles: true, composed: true };
    this.dispatchEvent(new CustomEvent("haptic", options));
  }
}

// Home Assistant replaces customElements, and 2026.10 may load this file before that.
customElements.whenDefined("home-assistant").then(() => {
  if (customElements.get(TYPE)) {
    return;
  }
  customElements.define(TYPE, CoreElecRemote);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: TYPE,
    name: "CoreELEC remote",
    description: "The keys of a remote for Kodi on a CoreELEC box",
    preview: true,
    documentationURL: "https://github.com/chodeus/ha-coreelec#remote-dashboard",
    getEntitySuggestion: (hass, entity) =>
      isPlayer(hass, entity)
        ? { config: { type: `custom:${TYPE}`, entity } }
        : null,
  });
});
