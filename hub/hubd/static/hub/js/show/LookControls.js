// The editor's filters and effects, for the feed the view works on (user, 2027-01-01). The
// filter tiles show the last small picture of the camera that's on through each filter.
import { useEffect, useRef } from "preact/hooks";
import { html } from "shared/html.js";
import { LookRenderer, SMALL_TABLE } from "/editor/js/look/look-renderer.js";

const TILE = { width: 112, height: 63 };

export function LookControls({ store }) {
  const { filter, strength, effects } = store.state.look;
  const chosen = store.looks && store.looks.filters.find(one => one.id === filter);
  const liveEffects = store.looks ? store.looks.effects : [];
  const changed = filter !== "normal" || Object.keys(effects).length > 0;
  const button = effect => html`
    <button key=${effect.id} title=${effect.note} aria-pressed=${String(effects[effect.id] != null)} onClick=${() => store.toggleEffect(effect)}>${effect.name}</button>`;
  return html`
    <section class="panel" aria-label="Look">
      <div class="look-head">
        <h2>look
          <small>${[chosen && filter !== "normal" ? chosen.name : "no filter", ...liveEffects.filter(e => effects[e.id] != null).map(e => e.name)].join(" · ")}</small></h2>
        ${changed && html`<button class="link" onClick=${() => store.setLook({ filter: "normal", strength: 1, effects: {} })}>clear</button>`}
      </div>
      ${filter !== "normal" && chosen && html`<${Strength} name=${chosen.name} value=${strength} onChange=${value => store.setLook({ strength: value })} />`}
      ${liveEffects.filter(effect => effects[effect.id] != null && !effect.on_or_off).map(effect => html`
        <${Strength} key=${effect.id} name=${effect.name} value=${effects[effect.id]}
                     onChange=${value => store.setLook({ effects: { ...store.state.look.effects, [effect.id]: value } })} />`)}
      ${store.looksDiffer && html`<button class="link" onClick=${() => store.lookOnAllFeeds()}>use this look on all feeds</button>`}
      ${store.looks && html`
        <div class="look-effects">${liveEffects.filter(effect => !effect.screens_only).map(button)}</div>
        <p class="look-group">art, for the screens only</p>
        <div class="look-effects">${liveEffects.filter(effect => effect.screens_only && !effect.needs_movement && !effect.at_cuts).map(button)}</div>
        <p class="look-group">art that needs movement: the small pictures don't show it</p>
        <div class="look-effects">${liveEffects.filter(effect => effect.needs_movement && !effect.at_cuts).map(button)}</div>
        <p class="look-group">at a change of camera: the small pictures don't show it</p>
        <div class="look-effects">${liveEffects.filter(effect => effect.at_cuts).map(button)}</div>
        <${FilterTiles} store=${store} />`}
    </section>`;
}

function Strength({ name, value, onChange }) {
  return html`<label class="show-slider"><span>${name}</span>
    <input type="range" min="0" max="100" value=${Math.round(value * 100)} aria-label=${name + " strength"} onInput=${event => onChange(event.target.value / 100)} />
    <output>${Math.round(value * 100)}</output></label>`;
}

function FilterTiles({ store }) {
  const tiles = useRef(new Map());
  const renderer = useRef(null);
  useEffect(() => {
    try { renderer.current = new LookRenderer(Object.assign(document.createElement("canvas"), TILE), { tableSize: SMALL_TABLE }); } catch { /* names only */ }
    return () => {
      const lose = renderer.current && renderer.current.gl.getExtension("WEBGL_lose_context");      // a browser allows only so many at once
      if (lose) lose.loseContext();
    };
  }, []);
  const still = store.stills[store.state.program];
  const drawn = useRef(0);             // how many so far: a new picture goes on from there, so all get their turn
  useEffect(() => {
    if (!still || !renderer.current) return undefined;
    let stopped = false;
    const picture = new Image();
    picture.src = still;
    picture.decode().then(async () => {
      const { filters } = store.looks;
      for (let count = 0; count < filters.length && !stopped; count++) {
        const one = filters[drawn.current++ % filters.length];
        renderer.current.setLook({}, store.looks.adjustments, one.grade, 1);
        renderer.current.render(picture, {}, 0);
        const tile = tiles.current.get(one.id);
        if (tile) tile.getContext("2d").drawImage(renderer.current.gl.canvas, 0, 0);
        await new Promise(resolve => setTimeout(resolve, 10));      // the buttons stay quick meanwhile
      }
    }).catch(() => {});
    return () => { stopped = true; };
  }, [still]);
  return html`
    <div class="look-filters">${store.looks.filters.map(one => html`
      <button key=${one.id} aria-pressed=${String(store.state.look.filter === one.id)}
              onClick=${() => store.setLook({ filter: one.id, strength: 1 })}>
        <canvas ...${TILE} ref=${element => { if (element) tiles.current.set(one.id, element); }}></canvas><span>${one.name}</span></button>`)}</div>`;
}
