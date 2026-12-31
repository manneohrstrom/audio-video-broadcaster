// The timeline: a label column (one per lane) and the canvas. The canvas is redrawn every
// frame from the store; the labels are ordinary components.
import { useEffect, useRef } from "preact/hooks";
import { html } from "./html.js";
import { layoutLanes, TimelineDrawing, readColours } from "../timeline/timeline-drawing.js";
import { attachTimelinePointer } from "../timeline/timeline-pointer.js";
import { everyFrame } from "../frame-loop.js";
import { Icon } from "shared/icons.js";
import { positionText } from "./SyncBar.js";

export function Timeline({ store, transport, thumbnailsByCamera, waveform, compact = false }) {
  const canvasRef = useRef(null);
  const wrapperRef = useRef(null);
  // The Music lane shows after an AI cut (its run loaded). App.js keys the timeline on it:
  // the canvas height below is set once.
  const { lanes, height } = layoutLanes(store.cameras, { compact, sync: store.syncMode, music: !compact && !store.syncMode && !!store.music });

  useEffect(() => {
    const canvas = canvasRef.current;
    const pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    const drawing = new TimelineDrawing(store, thumbnailsByCamera, waveform, readColours(canvas));
    let width = 0;
    const resize = new ResizeObserver(() => {
      width = wrapperRef.current.clientWidth;
      canvas.width = Math.round(width * pixelRatio);
      canvas.height = Math.round(height * pixelRatio);
      canvas.style.height = `${height}px`;
      store.setTimelineWidth(width);
      store.notify();
    });
    resize.observe(wrapperRef.current);
    const detachPointer = attachTimelinePointer(canvas, store, () => lanes, transport);
    const stopDrawing = everyFrame(() => {
      if (!width) return;
      const context = canvas.getContext("2d");
      context.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      drawing.waveform = waveform;
      drawing.draw(context, width, lanes, height);
    });
    return () => { resize.disconnect(); detachPointer(); stopDrawing(); };
  }, [waveform]);

  const onAir = store.cameraAt(store.playheadSeconds);
  return html`
    <section class="timeline" aria-label="Timeline">
      <div class="lane-labels" style=${{ height: `${height}px` }}>
        ${lanes.map(lane => {
          const style = { top: `${lane.top}px`, height: `${lane.height}px` };
          if (lane.type === "program") return html`<div class="lane-label" style=${style}><div><strong>Video</strong><small>what's showing</small></div></div>`;
          if (lane.type === "music") return html`<div class="lane-label" style=${style} title="What the smart cut heard: hover a section or a mark"><div><strong>Music</strong><small>as Gemini heard it</small></div></div>`;
          if (lane.type === "waveform") return html`<${AudioLabel} store=${store} transport=${transport} style=${style} />`;
          if (lane.type !== "camera") return null;
          const camera = lane.camera;
          return html`
            <button class=${"lane-label camera" + (onAir === camera ? " on-air" : "")}
                    style=${{ ...style, "--camera-colour": `var(--color-camera-${(camera.index % 6) + 1})` }}
                    title=${store.syncMode ? `Show ${camera.label} (key ${camera.number})` : `Show ${camera.label} from the playhead (key ${camera.number})`}
                    onClick=${() => store.cutToCameraAtPlayhead(camera)}>
              <span class="camera-key">${camera.number}</span>
              <span class="camera-name"><strong>${camera.label}</strong>
                <small>${camera.label !== camera.id ? camera.id + " · " : ""}${camera.kind === "phone" ? "phone" : "Pi camera"}${camera.is_sync_server ? " · sync" : ""}${camera.thumbnails_ready ? "" : " · pictures coming"}</small></span>
            </button>`;
        })}
      </div>
      <div class="timeline-canvas" ref=${wrapperRef}>
        <canvas ref=${canvasRef}
                aria-label="Cameras over the song. Hover to look; drag on a camera to use it for that stretch; drag a shot to slide it."></canvas>
      </div>
    </section>`;
}

/** The audio track's name: a triangle when a newer file was uploaded, and the pencil that opens Sync (user, 2026-12-31). */
function AudioLabel({ store, transport, style }) {
  const { newer_audio: newer, bounce } = store.project;
  return html`
    <div class="lane-label audio" style=${style}>
      <div><strong>Audio${newer && html`<span class="older-audio" role="img" aria-label="Older audio"
          title=${`This edit has older audio: ${newer} is newer. "Update with latest audio" in the Cut step uses it`}><${Icon} name="warning" size=${14} /></span>`}</strong>
        <small>${store.syncMode ? "drag to move it" : bounce.file_name}</small></div>
      ${!store.syncMode && !store.viewing && html`<button class="lane-edit" aria-label="Sync audio" onClick=${() => { transport.pause(); store.openSync(); }}
          title=${`Sync audio: move it against the video. It sits ${positionText(store)}`}><${Icon} name="pencil" size=${15} /></button>`}
    </div>`;
}
