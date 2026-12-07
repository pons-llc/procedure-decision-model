// 未来像のコンセプト動画(web/future.html)の録画。早送りなし。最後のまとめを 6 秒以上映す。
// 使い方: web/server.py を起動した状態で node scripts/record-future.js <出力フォルダ>(Ollama は不要)
// Playwright(npx のキャッシュ)と同梱の ffmpeg、MP4 は scripts/mjpeg2mp4.swift を使う。パスは環境変数 PLAYWRIGHT_CORE / FFMPEG で指定する。
// PLAYWRIGHT_CORE: playwright-core のパス(未指定なら通常の require)。FFMPEG: ffmpeg のパス(未指定なら PATH の ffmpeg)
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const FFMPEG = process.env.FFMPEG || "ffmpeg";
const FPS = 25, HOLD = 8;  // 最後の「実現に必要なこと」は文章が多いので長めに

(async () => {
  const out = process.argv[2];
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1080, height: 1080 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const frames = [];
  const cdp = await ctx.newCDPSession(page);
  cdp.on("Page.screencastFrame", f => {
    frames.push({ t: f.metadata.timestamp, data: Buffer.from(f.data, "base64") });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });
  await page.goto("http://127.0.0.1:8765/future#auto");
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 85, everyNthFrame: 1 });
  await page.waitForFunction(() => window.__end, null, { timeout: 300000 });
  await page.waitForTimeout(1500);  // まとめのフェードを待つ
  await cdp.send("Page.stopScreencast");
  const end = Date.now() / 1000;
  await page.screenshot({ path: path.join(out, "final.png") });
  // 最後のコマは正式なスクリーンショットにして、HOLD 秒引き伸ばす
  frames.push({ t: end, data: await page.screenshot({ type: "jpeg", quality: 90 }) });
  await browser.close();

  const t0 = frames[0].t, tEnd = end + HOLD;
  const seq = [];
  let j = 0;
  for (let r = t0; r <= tEnd; r += 1 / FPS) {
    while (j + 1 < frames.length && frames[j + 1].t <= r) j++;
    seq.push(frames[j].data);
  }
  const raw = path.join(out, "frames.mjpeg");
  fs.writeFileSync(raw, Buffer.concat(seq));
  const run = (cmd, args) => new Promise(res => spawn(cmd, args, { stdio: "inherit" }).on("close", res));
  await run(FFMPEG, ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "mjpeg", "-i", "file:" + raw,
    "-c:v", "libvpx", "-b:v", "4M", "-pix_fmt", "yuv420p", path.join(out, "demo.webm")]);
  await run("swift", [path.join(__dirname, "mjpeg2mp4.swift"), raw, path.join(out, "demo.mp4"), String(FPS)]);
  console.log(JSON.stringify({ frames: frames.length, video_sec: (seq.length / FPS).toFixed(1) }));
})();
