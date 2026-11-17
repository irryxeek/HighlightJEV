import { formatSeconds as seconds } from './model.mjs';

const el = (tag, className = '', text = '') => {
  const node = document.createElement(tag); node.className = className; node.textContent = text; return node;
};
const label = ([a, b]) => `${seconds(a)}–${seconds(b)} 秒`;

export class VideoComparison {
  constructor(target, onCandidate) {
    this.target = target; this.onCandidate = onCandidate; this.key = ''; this.qid = null;
    const heading = el('div', 'video-comparison-heading');
    heading.append(el('h3', '', '观看视频：GT 标注与 Direct 预测'), el('p', '', '两侧播放同一原视频的指定区间，到终点自动暂停。GT 是 query 对应的 grounding 标注。'));
    this.queryLabel = el('p', 'video-query'); heading.append(this.queryLabel);
    this.error = el('p', 'video-error'); this.error.hidden = true;
    const grid = el('div', 'video-comparison-grid');
    this.players = ['gt', 'direct'].map(kind => {
      const card = el('section', `video-card ${kind}`), title = el('h4', '', kind === 'gt' ? '数据集 GT 标注片段' : 'Qwen Direct 预测片段');
      const select = el('select'); select.id = `${kind}-clip-select`; select.setAttribute('aria-label', title.textContent);
      const video = el('video'); video.id = `${kind}-video`; video.controls = true; video.playsInline = true; video.muted = true; video.preload = 'metadata';
      const info = el('p', 'video-clip-info'), error = el('p', 'video-error'); error.hidden = true;
      const controls = el('div', 'video-transport'), play = el('button', 'video-play', '▶ 播放本段'), reset = el('button', 'text-button', '回到起点');
      play.type = reset.type = 'button'; play.id = `${kind}-clip-play`;
      controls.append(play, reset); card.append(title, select, video, controls, info, error); grid.append(card);
      const player = { kind, select, video, info, error, play, reset, clips: [], index: 0, source: '', timer: null, frameCallback: null, seekingStart: false };
      select.addEventListener('change', () => {
        this.pause();
        if (kind === 'direct') this.onCandidate(Number(select.value) + 1);
        else this.choose(player, Number(select.value));
      });
      reset.addEventListener('click', () => { this.stop(player); this.seekStart(player); });
      play.addEventListener('click', async () => {
        if (!player.clips.length) return;
        if (!video.paused) { video.pause(); return; }
        this.players.filter(p => p !== player).forEach(p => this.stop(p));
        const [start, end] = player.clips[player.index];
        if (video.currentTime < start || video.currentTime >= end - .04) this.seekStart(player);
        try { await video.play(); } catch (e) { error.hidden = false; error.textContent = `播放失败：${e.message}`; }
      });
      video.addEventListener('loadedmetadata', () => this.seekStart(player));
      video.addEventListener('play', () => {
        this.players.filter(p => p !== player).forEach(p => this.stop(p));
        if (!player.clips.length) { video.pause(); return; }
        const [start, end] = player.clips[player.index];
        if (video.currentTime < start || video.currentTime >= end - .04) this.seekStart(player);
        play.textContent = 'Ⅱ 暂停'; this.watch(player);
      });
      video.addEventListener('pause', () => { play.textContent = '▶ 播放本段'; this.cancelWatch(player); });
      video.addEventListener('ratechange', () => { if (!video.paused) this.watch(player); });
      video.addEventListener('seeked', () => {
        if (!player.clips.length) return;
        const [start, end] = player.clips[player.index];
        if (video.currentTime < start - .05 || video.currentTime > end + .05) this.seekStart(player);
        if (!video.paused) this.watch(player);
        this.updateInfo(player);
      });
      video.addEventListener('timeupdate', () => { this.checkEnd(player); this.updateInfo(player); });
      video.addEventListener('error', () => {
        error.hidden = false; error.textContent = '原视频读取或解码失败，请刷新页面重试；没有替换为采样帧。';
      });
      return player;
    });
    this.note = el('p', 'video-source-note');
    target.append(heading, this.error, grid, this.note);
  }
  cancelWatch(p) {
    clearTimeout(p.timer); p.timer = null;
    if (p.frameCallback !== null && p.video.cancelVideoFrameCallback) p.video.cancelVideoFrameCallback(p.frameCallback);
    p.frameCallback = null;
  }
  stop(p) { p.video.pause(); this.cancelWatch(p); }
  pause() { this.players.forEach(p => this.stop(p)); }
  seekStart(p) {
    if (p.clips.length && p.video.readyState >= 1) p.video.currentTime = p.clips[p.index][0];
    this.updateInfo(p);
  }
  checkEnd(p) {
    if (!p.clips.length || p.video.paused) return;
    const end = p.clips[p.index][1];
    if (p.video.currentTime >= end - .02) {
      this.stop(p); if (Math.abs(p.video.currentTime - end) > .02) p.video.currentTime = end;
    }
  }
  watch(p) {
    this.cancelWatch(p);
    if (p.video.paused || !p.clips.length) return;
    const remaining = p.clips[p.index][1] - p.video.currentTime;
    p.timer = setTimeout(() => { this.checkEnd(p); if (!p.video.paused) this.watch(p); }, Math.max(30, remaining / p.video.playbackRate * 1000));
    if (p.video.requestVideoFrameCallback) {
      const step = () => { this.checkEnd(p); if (!p.video.paused) p.frameCallback = p.video.requestVideoFrameCallback(step); };
      p.frameCallback = p.video.requestVideoFrameCallback(step);
    }
  }
  choose(p, index) {
    this.stop(p); p.index = Math.max(0, Math.min(index, p.clips.length - 1)); p.select.value = String(p.index);
    this.seekStart(p);
  }
  updateInfo(p) {
    p.info.textContent = p.clips.length ? `片段 ${p.index + 1} / ${p.clips.length} · ${label(p.clips[p.index])} · 当前 ${seconds(p.video.currentTime, 2)} 秒` : '当前没有可播放的区间。';
  }
  render(row, visible) {
    this.target.hidden = !visible;
    if (!visible) { this.pause(); return; }
    const media = row.media, key = `${row.id}|${media?.available}|${media?.gt_available}`;
    if (this.key === key) return;
    this.pause(); this.key = key;
    this.queryLabel.textContent = `QID ${row.qid} · ${row.query}`;
    this.error.hidden = Boolean(media?.available);
    this.error.textContent = media?.error || '没有绑定原视频。';
    const sameQuery = this.qid === row.qid; this.qid = row.qid;
    this.players.forEach(p => {
      const index = p.kind === 'gt' ? (sameQuery ? p.index : 0) : row.candidate_rank - 1;
      p.clips = media?.available ? (p.kind === 'gt' ? (media.gt_available ? media.gt_windows : []) : media.direct_windows) : [];
      p.select.replaceChildren(...p.clips.map((clip, i) => { const option = el('option', '', `${p.kind === 'gt' ? 'GT' : '候选'} ${i + 1} · ${label(clip)}`); option.value = String(i); return option; }));
      p.play.disabled = p.reset.disabled = p.select.disabled = !p.clips.length;
      p.video.hidden = !p.clips.length; p.error.hidden = true;
      if (!p.clips.length) {
        p.video.removeAttribute('src'); p.video.load(); p.source = '';
        this.updateInfo(p); return;
      }
      if (p.source !== media.media_sha256) {
        p.source = media.media_sha256; p.video.src = media.url; p.video.load();
      }
      this.choose(p, index);
    });
    this.note.textContent = `原 Direct 基模：${media?.direct_model || '未保存'}。所有区间使用本条视频的时间轴。默认静音，可手动开启原音轨；verifier 当时只读取稀疏图像。`;
  }
}
