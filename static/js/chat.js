document.addEventListener('DOMContentLoaded', () => {
  const log = document.getElementById('chat-log');
  const input = document.getElementById('chat-input');
  const send = document.getElementById('chat-send');
  if (!log || !input || !send) return;

  const me = log.dataset.me, other = log.dataset.other;
  const socket = io();

  socket.on('connect', () => socket.emit('join', { uid: me, to: other }));

  function append(m){
    const div = document.createElement('div');
    div.className = 'msg ' + (String(m.sender) === String(me) ? 'me' : 'other');
    const b = document.createElement('div');
    b.className = 'bubble';
    b.textContent = m.text + '  ·  ' + (m.ts || '');
    div.appendChild(b); log.appendChild(div); log.scrollTop = log.scrollHeight;
  }

  socket.on('recv', append);

  send.addEventListener('click', () => {
    const text = input.value.trim();
    if (!text) return;
    socket.emit('send', { sender: Number(me), receiver: Number(other), text });
    input.value = '';
  });
});
