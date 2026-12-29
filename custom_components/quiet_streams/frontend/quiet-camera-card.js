// Quiet camera card: a still picture that refreshes by itself. Tap it to watch live.
// The stream is open only while the live view is on the screen.
const STYLE = `
  :host { display: block; }
  ha-card { position: relative; overflow: hidden; cursor: pointer; background: #000; height: 100%; }
  ha-card:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  img[hidden] { display: none; }
  .wait { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: #aaa; font-size: 14px; }
  .name { position: absolute; left: 0; right: 0; bottom: 0; padding: 10px 12px; background: rgba(0, 0, 0, .45); color: #fff; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .name:empty { display: none; }`;
const LIVE = `
  .qs { position: fixed; inset: 0; z-index: 9999; background: #000; color: #fff; display: flex; align-items: center; justify-content: center; font-family: var(--ha-font-family-body, Roboto, sans-serif); }
  .qs .box { width: min(100vw, calc(100vh * 16 / 9)); position: relative; }
  .qs img, .qs video { width: 100%; max-height: 100vh; object-fit: contain; display: block; }
  .qs img { opacity: .5; }
  .qs video.new { position: absolute; inset: 0; opacity: 0; }
  .qs .title { position: absolute; top: 16px; left: 20px; font-size: 18px; text-shadow: 0 0 6px #000; }
  .qs .note { position: absolute; bottom: 20px; left: 0; right: 0; text-align: center; text-shadow: 0 0 6px #000; pointer-events: none; }
  .qs button { position: absolute; top: 8px; right: 12px; width: 44px; height: 44px; border: 0; border-radius: 50%; background: rgba(0, 0, 0, .5); color: #fff; font-size: 22px; cursor: pointer; z-index: 1; }`;
const wait = (ms) => new Promise((done) => setTimeout(done, ms));

class QuietCameraCard extends HTMLElement {
  static getStubConfig(hass, entities, all) {
    const cameras = (all || entities || []).filter((e) => e.startsWith('camera.'));
    return { entity: cameras[0] || '' };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: 'entity', required: true, selector: { entity: { domain: 'camera' } } },
        { name: 'name', selector: { text: {} } },
        { name: 'quality', default: 'medium', selector: { select: { mode: 'dropdown', options: [
          { value: 'high', label: 'High' }, { value: 'medium', label: 'Medium' }, { value: 'low', label: 'Low' }] } } },
        { name: 'refresh', default: 10, selector: { number: { min: 2, max: 300, mode: 'box', unit_of_measurement: 's' } } },
        { name: 'aspect_ratio', selector: { text: {} } },
      ],
      computeLabel: (s) => ({ name: 'Name (optional)', quality: 'Live quality', refresh: 'New picture every', aspect_ratio: 'Shape, such as 16:9' }[s.name]),
    };
  }

  setConfig(config) {
    if (!config.entity || !config.entity.startsWith('camera.')) throw new Error('Choose a camera');
    this._config = config;
    if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card tabindex="0" role="button"><img alt="" hidden><div class="wait">Loading</div><div class="name"></div></ha-card>`;
    const card = this.shadowRoot.querySelector('ha-card');
    const [w, h] = String(config.aspect_ratio || '16:9').split(/[:/x]/).map(Number);
    card.style.aspectRatio = w > 0 && h > 0 ? `${w} / ${h}` : '16 / 9';
    card.onclick = () => this._open();
    card.onkeydown = (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); this._open(); } };
    this._img = this.shadowRoot.querySelector('img');
    this._named = null;
    this._stop();
    if (this.isConnected) this._start();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._player) this._player.hass = hass;
    const name = this._name();
    if (name !== this._named) {
      this._named = name;
      this.shadowRoot.querySelector('.name').textContent = name;
      this.shadowRoot.querySelector('ha-card').setAttribute('aria-label', `Watch ${name} live`);
    }
    if (first) this._picture();
  }

  _name() {
    const state = this._hass && this._hass.states[this._config.entity];
    return this._config.name ?? ((state && state.attributes.friendly_name) || this._config.entity);
  }

  connectedCallback() { if (this._config) this._start(); }
  disconnectedCallback() { this._stop(); this._close(); }

  _start() {
    if (this._timer) return;
    this._seen = true;
    this._watcher = new IntersectionObserver((list) => {
      this._seen = list[list.length - 1].isIntersecting;
      if (this._seen) this._picture();
    }, { rootMargin: '150px' });
    this._watcher.observe(this);
    this._timer = setInterval(() => this._picture(), Math.max(2, Number(this._config.refresh) || 10) * 1000);
  }

  _stop() {
    clearInterval(this._timer);
    this._timer = null;
    if (this._watcher) this._watcher.disconnect();
  }

  // Still pictures come from Home Assistant's own camera address and need no stream.
  async _picture() {
    if (this._busy || !this._hass || !this._seen || !this.isConnected || document.hidden || this._view) return;
    this._busy = true;
    try {
      const answer = await this._hass.fetchWithAuth(`/api/camera_proxy/${this._config.entity}?width=800`);
      if (!answer.ok) throw new Error(answer.status);
      const old = this._url;
      this._url = URL.createObjectURL(await answer.blob());
      this._img.src = this._url;
      this._img.hidden = false;
      this.shadowRoot.querySelector('.wait').textContent = '';
      if (old) setTimeout(() => URL.revokeObjectURL(old), 1000);
    } catch (err) {
      if (!this._url) this.shadowRoot.querySelector('.wait').textContent = 'No picture';
    } finally {
      this._busy = false;
    }
  }

  async _open() {
    if (this._view || !this._hass) return;
    const view = document.createElement('div');
    view.className = 'qs';
    view.setAttribute('role', 'dialog');
    view.setAttribute('aria-modal', 'true');
    view.innerHTML = `<style>${LIVE}</style><div class="box"></div><div class="title"></div><div class="note" role="status">Opening the camera</div><button aria-label="Close">\u2715</button>`;
    view.querySelector('.title').textContent = this._name();
    view.setAttribute('aria-label', this._name());
    if (this._url) {
      const still = document.createElement('img');
      still.src = this._url;
      still.alt = '';
      view.querySelector('.box').append(still);
    }
    this._view = view;
    // Inside Home Assistant's own element, so that its player finds the connection.
    const app = document.querySelector('home-assistant');
    ((app && app.shadowRoot) || document.body).append(view);
    view.querySelector('button').focus();
    setTimeout(() => { view.onclick = (ev) => { ev.stopPropagation(); this._close(); }; }, 300);
    this._key = (ev) => { if (ev.key === 'Escape') this._close(); };
    this._back = () => this._close(true);
    this._hide = () => { if (document.hidden) this._close(); };
    window.addEventListener('keydown', this._key);
    window.addEventListener('popstate', this._back);
    document.addEventListener('visibilitychange', this._hide);
    history.pushState({ quietCamera: true }, '');

    const note = (text, fade) => {
      const line = view.querySelector('.note');
      line.textContent = text;
      if (fade) setTimeout(() => { line.textContent = ''; }, 2500);
    };
    const quality = this._config.quality || 'medium';
    let supported = true;
    try {
      await this._watch(view, { quality });
      if (this._view !== view) return;
      if (await this._direct(view, quality)) { note('Live. Tap to close.', true); return; }
    } catch (err) {
      if (this._view !== view) return;
      supported = err && err.code !== 'not_supported' && err.code !== 'unknown_command';
    }
    if (this._view !== view) return;
    this._hangUp();
    // No direct connection, for example away from home: use Home Assistant's player.
    if (supported) {
      try {
        await this._watch(view, {});
      } catch (err) {
        if (this._view === view) note((err && err.message) || 'The camera did not open');
        return;
      }
      for (let i = 0; i < 20 && this._view === view; i++) {
        const state = this._hass.states[this._config.entity];
        if (state && (state.attributes.supported_features || 0) & 2) break;
        await wait(300);
      }
    }
    if (this._view !== view) return;
    const helpers = await window.loadCardHelpers();
    if (this._view !== view) return;
    this._player = helpers.createCardElement({
      type: 'picture-entity', entity: this._config.entity, camera_view: 'live',
      aspect_ratio: '16:9', show_name: false, show_state: false, tap_action: { action: 'none' }, hold_action: { action: 'none' },
    });
    this._player.hass = this._hass;
    view.querySelector('.box').replaceChildren(this._player);
    note('Tap to close.', true);
  }

  // Home Assistant keeps the stream open for as long as this subscription lasts.
  async _watch(view, options) {
    const end = await this._hass.connection.subscribeMessage(() => {}, { type: 'quiet_streams/watch', entity_id: this._config.entity, ...options });
    if (this._view !== view) { end().catch(() => {}); return; }
    const before = this._end;
    this._end = end;
    if (before) before().catch(() => {});
  }

  async _direct(view, quality) {
    if (!window.RTCPeerConnection) return false;
    const pc = new RTCPeerConnection();
    this._pc = pc;
    const video = document.createElement('video');
    video.muted = video.autoplay = video.playsInline = true;
    video.className = 'new';
    const media = new MediaStream();
    pc.ontrack = (ev) => { media.addTrack(ev.track); video.srcObject = media; };
    pc.addTransceiver('video', { direction: 'recvonly' });
    pc.addTransceiver('audio', { direction: 'recvonly' });
    await pc.setLocalDescription(await pc.createOffer());
    for (let i = 0; i < 15 && pc.iceGatheringState !== 'complete'; i++) await wait(100);
    let answer;
    try {
      ({ answer } = await this._hass.callWS({ type: 'quiet_streams/offer', entity_id: this._config.entity, quality, offer: pc.localDescription.sdp }));
    } catch (err) {
      return false;
    }
    if (this._view !== view || this._pc !== pc) return false;
    const box = view.querySelector('.box');
    box.append(video);
    const playing = new Promise((done) => {
      video.addEventListener('playing', () => done(true), { once: true });
      pc.addEventListener('connectionstatechange', () => { if (pc.connectionState === 'failed') done(false); });
      setTimeout(() => done(false), 8000);
    });
    await pc.setRemoteDescription({ type: 'answer', sdp: answer });
    video.play().catch(() => {});
    if (!(await playing) || this._view !== view) { video.remove(); return false; }
    video.className = '';
    box.replaceChildren(video);
    return true;
  }

  _hangUp() {
    if (this._pc) this._pc.close();
    this._pc = null;
  }

  _close(fromBack) {
    if (!this._view) return;
    this._view.remove();
    this._view = this._player = null;
    this._hangUp();
    if (this._end) this._end().catch(() => {});
    this._end = null;
    window.removeEventListener('keydown', this._key);
    window.removeEventListener('popstate', this._back);
    document.removeEventListener('visibilitychange', this._hide);
    if (!fromBack && history.state && history.state.quietCamera) history.back();
    this._picture();
  }

  getCardSize() { return 3; }
  getGridOptions() { return { columns: 6, min_columns: 3 }; }
}

if (!customElements.get('quiet-camera-card')) {
  customElements.define('quiet-camera-card', QuietCameraCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: 'quiet-camera-card',
    name: 'Quiet camera',
    description: 'A camera picture. Tap it to watch live. The stream is open only while you watch.',
    preview: false,
    documentationURL: 'https://github.com/aclure/ha-quiet-streams',
  });
}
