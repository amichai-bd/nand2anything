'use strict';
document.getElementById('login').addEventListener('submit', async (event) => {
  event.preventDefault();
  const message = document.getElementById('message');
  const field = document.getElementById('password');
  message.textContent = '';
  const response = await fetch('/api/login', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({password: field.value}),
  });
  field.value = '';
  if (response.ok) {
    window.location.replace('/');
    return;
  }
  const body = await response.json().catch(() => ({}));
  message.textContent = body.error || `login failed (${response.status})`;
});
