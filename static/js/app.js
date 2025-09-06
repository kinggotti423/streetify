document.addEventListener('DOMContentLoaded', async () => {
  // ---- Notifications realtime ----
  const uid = document.body.dataset.uid;
  const bell = document.getElementById('notif-count');
  const socket = io();
  if (uid) {
    socket.on('connect', () => socket.emit('join_user', { uid }));
    try {
      const res = await fetch('/api/notifications/unread_count'); 
      const {count} = await res.json(); if (bell) bell.textContent = count;
    } catch(e) {}
    socket.on('notify', (n) => {
      if (bell) bell.textContent = String(Number(bell.textContent||0) + 1);
      const f = document.createElement('div');
      f.className = 'flash info'; f.textContent = n.text;
      document.body.appendChild(f);
      setTimeout(()=>f.remove(), 3000);
    });
  }

  // ---- Continuous Player ----
  const audio = document.getElementById('audio');
  const now = document.getElementById('nowTitle');
  const playPauseBtn = document.getElementById('playPauseBtn');
  const nextBtn = document.getElementById('nextBtn');
  const prevBtn = document.getElementById('prevBtn');

  let queue = []; let idx = -1;

  function playAt(i){
    if (i<0 || i>=queue.length) return;
    idx = i;
    const item = queue[idx];
    audio.src = item.src; now.textContent = item.title || item.src;
    audio.play().catch(()=>{});
  }
  function collectTracks(scopeEl){
    const tracks = scopeEl.querySelectorAll('.track');
    const q = [];
    tracks.forEach(t => q.push({src:t.dataset.src, title:t.dataset.title||'Untitled'}));
    return q;
  }
  document.body.addEventListener('click', (e)=>{
    const a = e.target.closest('.track');
    if (!a) return;
    e.preventDefault();
    queue = [{src:a.dataset.src, title:a.dataset.title||'track'}];
    playAt(0);
  });
  document.querySelectorAll('.play-all').forEach(btn=>{
    btn.addEventListener('click', ()=>{
      const scope = btn.dataset.scope;
      const el = document.getElementById(scope);
      if (!el) return;
      queue = collectTracks(el);
      playAt(0);
    });
  });
  audio.addEventListener('ended', ()=> playAt(idx+1));
  playPauseBtn.addEventListener('click', ()=>{
    if (audio.paused) audio.play(); else audio.pause();
  });
  nextBtn.addEventListener('click', ()=> playAt(idx+1));
  prevBtn.addEventListener('click', ()=> playAt(idx-1));

  // ---- Background Music (ต้องกดเองครั้งแรกถึงจะเล่นได้) ----
  const bgm = document.getElementById('bgm');
  const bgmToggle = document.getElementById('bgmToggle');
  if (bgm && bgmToggle) {
    bgmToggle.addEventListener('click', ()=>{
      if (bgm.paused) { bgm.play().catch(()=>{}); } else { bgm.pause(); }
    });
  }
});
