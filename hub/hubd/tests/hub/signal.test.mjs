import test from "node:test";
import assert from "node:assert/strict";
import { copyingFrom, describeCamera, describeScreen, gauges, networkOf, otherTraffic, verdict } from "../../static/hub/js/signal.js";

const screen = { mbps: 8.9, silent: false, lost_percent: 0, sent_fps: 30, shown_fps: 30 };
const traffic = { in_mbps: 20, out_mbps: 28, link_mbps: 1000, video_in_mbps: 19, video_out_mbps: 26.7,
                  cameras: { cam1: { on_air: true, mbps: 5, lost_percent: 0 }, cam4: { on_air: true, mbps: 5, lost_percent: 0 }, "phone-aaaa": { on_air: true, mbps: 9, lost_percent: 0 } },
                  screens: [screen, screen, screen] };

const on = { online: true };

test("cameras in words", () => {
  assert.deepEqual(describeCamera("cam1", on, traffic.cameras.cam1), { tone: "good", text: "5.0 Mbit/s", mbps: 5 });
  assert.equal(describeCamera("cam2", { online: false }, undefined).tone, "off");
  assert.equal(describeCamera("cam2", on, { on_air: true, mbps: 0 }).text, "on air, not on a screen");     // the hub only fetches what is watched
  assert.equal(describeCamera("cam3", on, { on_air: true, mbps: 0, sent_mbps: 1.5 }).text, "1.5 Mbit/s · not on a screen");
  assert.equal(describeCamera("cam1", on, { on_air: true, mbps: 7.5, sent_mbps: 9.1 }).text, "9.1 Mbit/s");
  assert.equal(describeCamera("cam3", on, { on_air: false, mbps: 0, sent_mbps: 0.1 }).text, "idle");
  assert.equal(describeCamera("phone-aaaa", on, { on_air: true, mbps: 0 }).tone, "warn");                   // a phone always sends
  assert.equal(describeCamera("phone-aaaa", on, { on_air: true, mbps: 7, lost_percent: 4 }).tone, "warn");
});

test("recordings on their way", () => {
  assert.equal(describeCamera("phone-aaaa", { online: true, recording: true }, { on_air: false, mbps: 0, recording_mbps: 14.2 }).text, "14.2 Mbit/s · its recording");
  assert.equal(describeCamera("cam1", { online: true, recording: true }, { on_air: false, mbps: 0, sent_mbps: 0.1 }).text, "recording on its card");
  assert.equal(copyingFrom({ status: "ingesting", step: "cam4 pulled" }), "cam4");
  assert.equal(copyingFrom({ status: "ingesting", step: "cam4 checked" }), null);
  assert.equal(copyingFrom({ status: "paused: rig busy", step: "cam4 pulled" }), null);
  assert.equal(copyingFrom(null), null);
  assert.equal(describeCamera("cam4", { online: true, copying: true }, { on_air: false, mbps: 0, sent_mbps: 18 }).text, "18.0 Mbit/s · its recording");
  assert.equal(describeCamera("cam4", on, { on_air: false, mbps: 0, sent_mbps: 1.8 }).text, "1.8 Mbit/s · stills");
});

test("a screen: its network or the device itself", () => {
  assert.equal(describeScreen(screen).text, "8.9 Mbit/s · 30 fps");
  assert.match(describeScreen({ ...screen, shown_fps: 18 }).text, /too slow: 18 of 30 fps/);
  assert.match(describeScreen({ ...screen, lost_percent: 5, shown_fps: 18 }).text, /loses 5 % on the way/);
  assert.equal(describeScreen({ ...screen, silent: true }).tone, "bad");
  assert.deepEqual(describeScreen({ ...screen, shown_fps: 0, hidden: true }), { tone: "idle", text: "8.9 Mbit/s · window hidden", mbps: 8.9 });
  assert.equal(describeScreen({ ...screen, mbps: 0 }).text, "waiting");
});

test("the screens' own Wi-Fi", () => {
  const there = { ...screen, on_screens_wifi: true }, elsewhere = { ...screen, on_screens_wifi: false };
  const own = { ...traffic, screens_wifi: "Screens", screens: [there, elsewhere, { ...screen, on_screens_wifi: null }],
                cameras: { ...traffic.cameras, "phone-aaaa": { ...traffic.cameras["phone-aaaa"], on_screens_wifi: true } } };
  assert.deepEqual(networkOf(there, own, true), { name: "Screens", own: true });
  assert.deepEqual(networkOf(elsewhere, own, true), { name: "main network", own: false });
  assert.equal(networkOf(elsewhere, own, false), null);                      // a phone that films may be on either
  assert.equal(networkOf(own.screens[2], own, true), null);                  // not known
  assert.equal(networkOf(there, { ...own, screens_wifi: null }, true), null);
  const [, wifi, others] = gauges(own);
  assert.deepEqual([wifi.label, wifi.note, wifi.of, Math.round(wifi.mbps * 10)], ["Screens Wi-Fi", "2 devices", null, 179]);
  assert.equal(Math.round((wifi.mbps + others.mbps) * 10), Math.round(gauges(traffic)[1].mbps * 10));      // the same total, in two
  assert.equal(verdict(own).text, "plenty of room");
});

test("how full it is", () => {
  const phones = n => Object.fromEntries(Array.from({ length: n }, (_, i) => [`phone-aaa${i}`, { on_air: false, mbps: 0, recording_mbps: 16 }]));
  assert.deepEqual(gauges(traffic).map(gauge => Math.round(gauge.mbps)), [10, 36, 28]);        // Pis; phones and screens; the busier way of the cable
  assert.equal(gauges({ ...traffic, cameras: { ...traffic.cameras, cam3: { on_air: true, mbps: 0, sent_mbps: 2 } } })[0].mbps, 12);
  assert.equal(verdict(traffic).text, "plenty of room");
  assert.match(verdict({ ...traffic, video_out_mbps: 0, screens: [], cameras: phones(6) }).text, /close to the most/);       // carried in December
  assert.match(verdict({ ...traffic, video_out_mbps: 0, screens: [], cameras: phones(7) }).text, /phones' and screens' Wi-Fi: more than/);
  assert.equal(verdict({ ...traffic, link_mbps: 40 }).text, "hub cable is filling up");
  assert.equal(verdict({ ...traffic, link_mbps: 40 }, "cam4").text, "copying a recording");
  assert.equal(verdict({ ...traffic, link_mbps: 30 }).tone, "bad");
  assert.equal(verdict({ ...traffic, screens: [screen, { ...screen, lost_percent: 3 }] }).text, "1 screen has trouble");
  assert.equal(verdict({ ...traffic, in_mbps: 0.2, out_mbps: 0.1, video_out_mbps: 0, cameras: {}, screens: [] }).text, "quiet");
  assert.deepEqual(otherTraffic(traffic), { in: 0, out: 0 });
  assert.equal(Math.round(otherTraffic({ ...traffic, in_mbps: 45 }).in), 24);
});
