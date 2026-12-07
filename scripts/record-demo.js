// 使い方: scripts/start-demo.sh を起動した状態で node scripts/record-demo.js <出力フォルダ>
// Playwright(npx のキャッシュ)と同梱の ffmpeg を使う。パスは環境変数 PLAYWRIGHT_CORE / FFMPEG で指定する。
// デモの録画: CDP の画面配信(JPEG)でコマを集め、Gemini の回答後〜ローカルの回答までを3倍速にして WebM に書き出す
// PLAYWRIGHT_CORE: playwright-core のパス(未指定なら通常の require)。FFMPEG: ffmpeg のパス(未指定なら PATH の ffmpeg)
const { chromium } = require(process.env.PLAYWRIGHT_CORE || "playwright-core");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const FFMPEG = process.env.FFMPEG || "ffmpeg";
const FPS = 25, SPEED = 3;

(async () => {
  const out = process.argv[2];
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1320, height: 880 }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  const frames = [];
  const cdp = await ctx.newCDPSession(page);
  cdp.on("Page.screencastFrame", f => {
    frames.push({ t: f.metadata.timestamp, data: Buffer.from(f.data, "base64") });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });
  const now = () => Date.now() / 1000;
  const marks = {};

  await page.goto("http://127.0.0.1:8765/#rec");
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 85, everyNthFrame: 1 });
  await page.waitForTimeout(6000);                     // イントロ
  await page.click("#run");
  await page.waitForSelector("#ph-gemini details.proc", { timeout: 600000 });
  await page.waitForTimeout(1500);
  await page.click("#ph-gemini details.proc >> nth=0 >> summary");
  await page.waitForTimeout(1500);
  await page.click("#ph-gemini details.proc >> nth=1 >> summary");
  await page.waitForTimeout(800);
  await page.$eval("#ph-gemini .chat", el => el.scrollBy({ top: 260, behavior: "smooth" }));
  await page.waitForTimeout(1500);
  await page.evaluate(() => window.setFast(true)); marks.fastStart = now();
  await page.waitForSelector("#ph-decision details.proc", { timeout: 600000 });
  marks.fastEnd = now(); await page.evaluate(() => window.setFast(false));
  await page.waitForTimeout(1500);
  await page.click("#ph-decision details.proc >> nth=0 >> summary");
  await page.waitForTimeout(1500);
  await page.click("#ph-decision details.proc >> nth=1 >> summary");
  await page.waitForTimeout(800);
  await page.$eval("#ph-decision .chat", el => el.scrollBy({ top: 260, behavior: "smooth" }));
  await page.waitForFunction(() => window.__done, null, { timeout: 60000 });
  await page.waitForTimeout(2500);
  await page.evaluate(() => window.showResult());
  await page.waitForTimeout(7000);                     // 比較結果を見せる(X などでループしても読めるように長めに)
  marks.end = now();  // 画面が止まっているとコマが来ないので、ここまで最後のコマを引き伸ばす
  await cdp.send("Page.stopScreencast");
  await page.screenshot({ path: path.join(out, "final.png") });
  // 画面配信の最後のコマはフェードの途中のことがあるので、正式なスクリーンショットを最後のコマにする
  frames.push({ t: marks.end, data: await page.screenshot({ type: "jpeg", quality: 90 }) });
  const verdict = await page.evaluate(() => document.querySelector("#panel").innerText);
  await browser.close();

  // コマを一定の速さに並べ直す(早送りの区間は実時間を3倍の速さで進める)
  const t0 = frames[0].t, tEnd = Math.max(frames[frames.length - 1].t, marks.end);
  const seq = [];
  let r = t0, j = 0;
  while (r <= tEnd) {
    while (j + 1 < frames.length && frames[j + 1].t <= r) j++;
    seq.push(frames[j].data);
    r += (r >= marks.fastStart && r < marks.fastEnd ? SPEED : 1) / FPS;
  }
  const raw = path.join(out, "frames.mjpeg");
  fs.writeFileSync(raw, Buffer.concat(seq));
  const file = path.join(out, "demo.webm");
  const ff = spawn(FFMPEG, ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-c:v", "mjpeg", "-i", "file:" + raw,
    "-c:v", "libvpx", "-b:v", "4M", "-pix_fmt", "yuv420p", file], { stdio: ["ignore", "inherit", "inherit"] });
  await new Promise(res => ff.on("close", res));
  // MP4(H.264)は macOS の AVFoundation で書き出す
  const mp4 = spawn("swift", [path.join(__dirname, "mjpeg2mp4.swift"), raw, path.join(out, "demo.mp4"), String(FPS)], { stdio: "inherit" });
  await new Promise(res => mp4.on("close", res));
  console.log(JSON.stringify({ frames: frames.length, out_frames: seq.length, video_sec: (seq.length / FPS).toFixed(1),
    real_sec: (tEnd - t0).toFixed(1), fast_sec: (marks.fastEnd - marks.fastStart).toFixed(1), file }));
  console.log(verdict);
})();
