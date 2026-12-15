"use strict";

const HARK_COOKIE_URL = "https://app.hark.com/";
const SESSION_COOKIE_NAMES = [
  "__Secure-hark.session_token",
  "better-auth.session_token",
];

const readButton = document.getElementById("read-token");
const tokenPanel = document.getElementById("token-panel");
const tokenField = document.getElementById("token");
const cookieNameLabel = document.getElementById("cookie-name");
const copyButton = document.getElementById("copy-token");
const toggleButton = document.getElementById("toggle-token");
const clearButton = document.getElementById("clear-token");
const status = document.getElementById("status");

function setStatus(message, isError = false) {
  status.textContent = message;
  status.dataset.error = String(isError);
}

async function findSessionCookie() {
  for (const name of SESSION_COOKIE_NAMES) {
    const cookie = await chrome.cookies.get({ url: HARK_COOKIE_URL, name });
    if (cookie && cookie.value) {
      return cookie;
    }
  }
  return null;
}

readButton.addEventListener("click", async () => {
  readButton.disabled = true;
  setStatus("Looking for a Hark session cookie…");
  try {
    const cookie = await findSessionCookie();
    if (!cookie) {
      tokenField.value = "";
      tokenPanel.hidden = true;
      setStatus("No supported session cookie found. Sign in to app.hark.com and try again.", true);
      return;
    }

    tokenField.value = cookie.value;
    tokenField.type = "password";
    cookieNameLabel.textContent = `Cookie name: ${cookie.name}`;
    tokenPanel.hidden = false;
    toggleButton.textContent = "Show";
    toggleButton.setAttribute("aria-pressed", "false");
    setStatus("Token loaded in this popup only. Copy it when ready.");
  } catch {
    tokenField.value = "";
    tokenPanel.hidden = true;
    setStatus("Could not read the cookie. Check that you are signed in to app.hark.com.", true);
  } finally {
    readButton.disabled = false;
  }
});

copyButton.addEventListener("click", async () => {
  if (!tokenField.value) {
    setStatus("Read a session token first.", true);
    return;
  }
  try {
    await navigator.clipboard.writeText(tokenField.value);
    setStatus("Session token copied to the clipboard.");
  } catch {
    setStatus("Clipboard access failed. Select and copy the token manually.", true);
  }
});

toggleButton.addEventListener("click", () => {
  const reveal = tokenField.type === "password";
  tokenField.type = reveal ? "text" : "password";
  toggleButton.textContent = reveal ? "Hide" : "Show";
  toggleButton.setAttribute("aria-pressed", String(reveal));
});

clearButton.addEventListener("click", () => {
  tokenField.value = "";
  tokenPanel.hidden = true;
  tokenField.type = "password";
  toggleButton.textContent = "Show";
  toggleButton.setAttribute("aria-pressed", "false");
  setStatus("Token cleared from this popup.");
});
