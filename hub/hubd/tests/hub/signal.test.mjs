import test from "node:test";
import assert from "node:assert/strict";
import { copyingFrom, describeCamera, describeScreen, groupsOf, screenStreams, verdict } from "../../static/hub/js/signal.js";

const screen = { mbps: 8.9, silent: false, lost_percent: 0, sent_fps: 30, shown_fps: 30 };
const traffic = { in_mbps: 20, out_mbps: 28, link_mbps: 1000, video_in_mbps: 19, video_out_mbps: 26.7,
                  cameras: { cam1: { on_air: true, mbps: 5, lost_percent: 0 }, cam4: { on_air: true, mbps: 5, lost_percent: 0 }, "phone-aaaa": { on_air: true, mbps: 9, lost_percent: 0 } },
                  screens: [screen, screen, screen] };

const on = { online: true };

test("cameras in words", () => {
  assert.deepEqual(describeCamera("cam1", on, traffic.cameras.cam1), { tone: "good", text: "5.0 Mbit/s · live", mbps: 5 });
  assert.equal(describeCamera("cam2", { online: false }, undefined).tone, "off");
  assert.equal(describeCamera("cam2", on, { on_air: true, mbps: 0 }).text, "on air, not on a screen");     // the hub only fetches what is watched
  assert.equal(describeCamera("cam3", on, { on_air: true, mbps: 0, sent_mbps: 1.5 }).text, "1.5 Mbit/s · not on a screen");
  assert.equal(describeCamera("cam1", on, { on_air: true, mbps: 7.5, sent_mbps: 9.1 }).text, "9.1 Mbit/s · live");
  assert.equal(describeCamera("cam3", on, { on_air: false, mbps: 0, sent_mbps: 0.1 }).text, "idle");
  assert.equal(describeCamera("phone-aaaa", on, { on_air: true, mbps: 0 }).tone, "warn");                   // a phone always sends
  assert.equal(describeCamera("phone-aaaa", on, { on_air: true, mbps: 7, lost_percent: 4 }).tone, "warn");
});

test("recordings on their way", () => {
  assert.equal(describeCamera("phone-aaaa", { online: true, recording: true }, { on_air: false, mbps: 0, recording_mbps: 14.2 }).text, "14.2 Mbit/s · recording");
  assert.equal(describeCamera("phone-aaaa", { online: true, percent: 43 }, { on_air: false, mbps: 0, recording_mbps: 14.2 }).text, "14.2 Mbit/s · its recording, 43 %");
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

test("groups by network, with the other traffic last", () => {
  const device = (id, kind, mbps, on) => ({ id, kind, mbps, seen: { on_screens_wifi: on } });
  const devices = [device("a", "screens", 9, true), device("b", "screens", 8, false), device("c", "screens", 7, true), device("d", "screens", 0, null)];
  const other = { in: [], out: [{ what: "youtube", mbps: 20 }, { what: "new thing", mbps: 3 }, { what: "archive", mbps: 4, on_screens_wifi: true }] };
  const shape = (...args) => groupsOf(...args).map(group => [group.name, group.mbps, group.devices.map(one => one.name || one.id)]);
  assert.deepEqual(shape(devices, { screens_wifi: "Gallery", other, others_on_screens_wifi: 2 }, "out"), [
    ["screens · Gallery", 16, ["a", "c"]], ["screens · main network", 8, ["b"]], ["screens", 0, ["d"]],       // d: not known yet
    ["other", 23, ["YouTube", "something else"]], ["other · Gallery", 4, ["archive, editor", "2 more devices"]]]);
  assert.deepEqual(shape(devices, { screens_wifi: null, other }, "in"), [["screens", 24, ["a", "b", "c", "d"]]]);
  assert.deepEqual(groupsOf([], { screens_wifi: null }, "in"), []);
});

test("a screen's video and audio are two streams", () => {
  assert.deepEqual(screenStreams(screen).streams.map(stream => stream.text), ["8.9 Mbit/s · 30 fps"]);
  const both = screenStreams({ ...screen, sound_mbps: 1.5 });
  assert.deepEqual(both.streams.map(stream => stream.text), ["video 8.9 Mbit/s · 30 fps", "audio 1.5 Mbit/s"]);
  assert.equal(both.mbps, 10.4);
  assert.equal(screenStreams({ ...screen, sound_mbps: 1.5, silent: true }).streams.length, 1);
});

test("the verdict", () => {
  assert.equal(verdict(traffic).text, "no trouble");
  assert.equal(verdict({ ...traffic, link_mbps: 40 }).text, "the hub's cable is filling up");
  assert.equal(verdict({ ...traffic, link_mbps: 40 }, "cam4").text, "copying a recording");
  assert.equal(verdict({ ...traffic, link_mbps: 30 }).tone, "bad");
  assert.equal(verdict({ ...traffic, screens: [screen, { ...screen, lost_percent: 3 }] }).text, "1 screen has trouble");
  assert.equal(verdict({ ...traffic, in_mbps: 0.2, out_mbps: 0.1, screens: [] }).text, "quiet");
});
