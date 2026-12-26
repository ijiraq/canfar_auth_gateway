"use strict";
const keys = ["authorization", "cookie", "assertion", "origin"];
const statusLine = document.getElementById("status");
function highlight() {
  document.querySelectorAll("td").forEach(cell => {
    cell.classList.toggle("yes", cell.textContent === "Yes");
  });
}
highlight();
const endpoint = new URL("ws", window.location.href);
endpoint.protocol = "wss:";
const socket = new WebSocket(endpoint);
let complete = false;
function finish(result) {
  if (complete) return;
  complete = true;
  for (const key of keys) {
    document.getElementById(key).textContent = result ? (result[key] ? "Yes" : "No") : "—";
  }
  highlight();
  statusLine.textContent = result ? "Both checks complete. The WebSocket has closed." :
    "WebSocket unavailable. The HTTP results above are still valid.";
}
socket.onmessage = event => finish(JSON.parse(event.data));
socket.onclose = socket.onerror = () => finish(null);
setTimeout(() => { if (!complete) { finish(null); socket.close(); } }, 10000);
