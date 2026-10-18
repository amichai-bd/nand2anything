'use strict';
// Small independent view; transport and board selection remain in bench.js.
function videoView(id, hasCamera, sendMessage) {
  const section = document.createElement('section');
  const title = document.createElement('h3'); title.textContent = 'Screen';
  const status = document.createElement('p'); status.textContent = 'No screen readback yet.';
  const canvas = document.createElement('canvas'); canvas.hidden = true;
  canvas.style.maxWidth = '100%'; canvas.style.imageRendering = 'pixelated';
  const refresh = document.createElement('button'); refresh.textContent = 'Refresh screen';
  refresh.onclick = () => sendMessage({type: 'screen-refresh', frames: true});
  section.append(title, status, refresh, canvas);
  let camera = null, cameraOn = false;
  if (hasCamera) {
    const toggle = document.createElement('button'); toggle.textContent = 'Watch board camera';
    camera = document.createElement('img'); camera.alt = 'DE2-115 board camera'; camera.hidden = true;
    camera.width = 640; camera.height = 480; camera.style.maxWidth = '100%';
    toggle.onclick = () => {
      cameraOn = !cameraOn; camera.hidden = !cameraOn;
      toggle.textContent = cameraOn ? 'Stop board camera' : 'Watch board camera';
      if (cameraOn) camera.src = `/api/boards/${encodeURIComponent(id)}/camera/stream`;
      else camera.removeAttribute('src');
    };
    camera.onerror = () => { status.textContent = 'Board camera unavailable; stop and retry after checking attachment.'; };
    section.append(toggle, camera);
  }
  return {section,
    connected() { sendMessage({type: 'screen-subscribe', enabled: true, frames: true}); },
    clear(reason) { canvas.hidden = true; status.textContent = reason; },
    message(message) {
      if (message.type === 'screen-invalidated') {
        this.clear(`Screen unavailable: ${message.reason}`); return true;
      }
      if (message.type === 'error' && message.action === 'screen') {
        this.clear(message.error); return true;
      }
      if (message.type !== 'screen') return false;
      status.textContent = `${message.kind} screen · ${message.fps} fps`;
      const frame = message.frame;
      if (!frame || frame.encoding !== 'rgb24-base64' || !Number.isInteger(frame.width) ||
          !Number.isInteger(frame.height) || frame.width < 1 || frame.width > 640 ||
          frame.height < 1 || frame.height > 480) { this.clear('Invalid screen frame'); return true; }
      try {
        const rgb = atob(frame.data);
        if (rgb.length !== frame.width * frame.height * 3) throw new Error('Invalid frame size');
        const rgba = new Uint8ClampedArray(frame.width * frame.height * 4);
        for (let i = 0, j = 0; i < rgb.length; i += 3, j += 4) {
          rgba[j] = rgb.charCodeAt(i); rgba[j+1] = rgb.charCodeAt(i+1);
          rgba[j+2] = rgb.charCodeAt(i+2); rgba[j+3] = 255;
        }
        canvas.width = frame.width; canvas.height = frame.height;
        canvas.getContext('2d').putImageData(new ImageData(rgba, frame.width, frame.height), 0, 0);
        canvas.hidden = false;
      } catch (_) { this.clear('Invalid screen frame'); }
      return true;
    }
  };
}
