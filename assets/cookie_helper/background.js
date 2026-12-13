"use strict";

// Minimal MV3 service worker: no background cookie scraping or silent uploads.
// All cookie reads and network submissions happen only after explicit user clicks in popup.js.
chrome.runtime.onInstalled.addListener(() => {
  // Reserved for future local state migrations if needed.
});
