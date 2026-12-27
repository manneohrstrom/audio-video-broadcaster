// Keeps the computer's screen on, also before LIVE. The browser's own wake lock isn't allowed
// on an http page, but it keeps the screen on while a video plays: a tiny one, drawn here.

export function keepAwake() {
  const canvas = Object.assign(document.createElement("canvas"), { width: 16, height: 16 });
  const context = canvas.getContext("2d");
  let light = false;
  setInterval(() => { light = !light; context.fillStyle = light ? "#010101" : "#000"; context.fillRect(0, 0, 16, 16); }, 1000);
  const video = Object.assign(document.createElement("video"), { muted: true, autoplay: true, playsInline: true, className: "keep-awake" });
  video.srcObject = canvas.captureStream();
  document.body.append(video);
  video.play().catch(() => {});
}
