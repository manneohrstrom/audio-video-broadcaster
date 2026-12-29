// One camera's live video over WebRTC, kept going: it reconnects by itself when the picture
// stops (Wi-Fi, a camera that restarts), for as long as it isn't closed.
//
// The offer goes through hubd (/api/live/watch, relay.py); the video comes from the hub's
// live server. Whether there is a picture is counted in frames received.
//
// A <video> goes black when its connection is closed. So a connection that has given a picture
// is kept, with that last picture standing, until the one after it has a picture too.

const PICTURE_LOST_MS = 2500;        // no new frame for this long: no picture
const FIRST_PICTURE_MS = 5000;       // a new connection gets this long to give one
const RETRY_MS = 700;

export class CameraStream {
  /** @param {string} id @param {() => void} onStream a new MediaStream is there */
  constructor(id, onStream) {
    this.id = id;
    this.onStream = onStream;
    /** @type {MediaStream | null} */
    this.stream = null;
    /** @type {RTCPeerConnection | null} */
    this.connection = null;
    /** @type {RTCPeerConnection | null} */
    this.lastWithPicture = null;       // an earlier connection, kept for its last picture
    this.closed = false;
    this.frames = 0;
    /** The browser's counters for this connection at the last check, for the monitor (report.js). */
    this.stats = null;
    this.lastFrameAt = 0;
    this.startedAt = 0;
    this.retryAt = 0;
    this.connect();
  }

  hasPicture(now = performance.now()) { return this.lastFrameAt > 0 && now - this.lastFrameAt < PICTURE_LOST_MS; }

  async connect() {
    if (this.frames > 0) {
      this.lastWithPicture?.close();
      this.lastWithPicture = this.connection;
      this.connection = null;
    }
    this.hangUp();
    this.startedAt = performance.now();
    this.retryAt = 0;
    const connection = this.connection = new RTCPeerConnection();
    const current = () => this.connection === connection && !this.closed;
    connection.ontrack = event => {
      if (!current()) return;
      this.stream = event.streams[0] || new MediaStream([event.track]);
      this.onStream();
    };
    try {
      connection.addTransceiver("video", { direction: "recvonly" });
      await connection.setLocalDescription(await connection.createOffer());
      const response = await fetch(`/api/live/watch/${this.id}`, {
        method: "POST", headers: { "Content-Type": "application/sdp" }, body: connection.localDescription.sdp });
      if (!response.ok) throw new Error(`the hub answered ${response.status}`);
      const answer = await response.text();
      if (current()) await connection.setRemoteDescription({ type: "answer", sdp: answer });
    } catch {
      if (current()) this.retryAt = performance.now() + RETRY_MS;
    }
  }

  /** The new connection's picture is on the page: the earlier connection can go. */
  dropEarlier() {
    this.lastWithPicture?.close();
    this.lastWithPicture = null;
  }

  /** Called every second or so: count frames, reconnect when they stay away. */
  async check() {
    const connection = this.connection;
    if (this.closed || !connection) return;
    const now = performance.now();
    if (this.retryAt) {
      if (now >= this.retryAt) this.connect();
      return;
    }
    let video = null;
    (await connection.getStats()).forEach(report => {
      if (report.type === "inbound-rtp" && report.kind === "video") video = report;
    });
    if (this.connection !== connection) return;
    const frames = video?.framesReceived || 0;
    this.stats = video && { connection, at: now, bytes: video.bytesReceived || 0, received: frames, decoded: video.framesDecoded || 0,
                            dropped: video.framesDropped || 0, packets: video.packetsReceived || 0, lost: video.packetsLost || 0 };
    if (frames > this.frames) this.lastFrameAt = now;
    this.frames = frames;
    if (connection.connectionState === "failed" || (now - this.startedAt > FIRST_PICTURE_MS && !this.hasPicture(now))) this.connect();
  }

  hangUp() {
    if (this.connection) this.connection.close();
    this.connection = null;
    this.stats = null;
    this.frames = 0;
  }

  close() {
    this.closed = true;
    this.dropEarlier();
    this.hangUp();
  }
}
