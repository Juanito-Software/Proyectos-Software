"""Structured, synchronous Playwright browser. No LLM, no arbitrary JS tool."""
from urllib.parse import urlparse

_SELECTOR = "input:not([type=hidden]),textarea,select,button,a[href],[role=button],[role=link],[role=searchbox],[contenteditable=true]"
_DESCRIBE = """e => {
  const r=e.getBoundingClientRect(), s=getComputedStyle(e);
  if (!r.width || !r.height || s.visibility==='hidden' || s.display==='none') return null;
  const href=e.tagName==='A' ? e.href : '';
  const renderer=e.closest('ytd-video-renderer,yt-lockup-view-model,ytd-rich-item-renderer');
  const sponsored=e.closest('ytd-ad-slot-renderer,ytd-promoted-video-renderer,ytd-promoted-sparkles-web-renderer,ytd-in-feed-ad-layout-renderer,yt-ad-slot-renderer');
  const videoTitle=renderer?.querySelector('#video-title, a#video-title-link, h3 a');
  const label=e.getAttribute('aria-label') || e.getAttribute('placeholder') ||
    e.getAttribute('title') || e.innerText || e.getAttribute('name') ||
    (videoTitle && (videoTitle.getAttribute('title') || videoTitle.innerText)) || '';
  // YouTube renderers and semantic video links on other pages.
  const media=!!(!sponsored && href && ((renderer && /\\/watch\\?/.test(href)) ||
    e.hasAttribute('data-video-result') || e.getAttribute('itemprop')==='video'));
  return {tag:e.tagName.toLowerCase(), role:e.getAttribute('role')||'',
    name:label.trim().replace(/\\s+/g,' ').slice(0,120), href,
    type:e.getAttribute('type')||'', editable:e.matches('input:not([readonly]),textarea:not([readonly]),[contenteditable=true]'),
    search_field:e.matches('input[type=search],input[name=search_query],input[name=q],textarea[name=q],input[role=searchbox],textarea[role=searchbox]') && !e.readOnly && !e.disabled,
    search_submit:e.matches('button#search-icon-legacy,button.ytSearchboxComponentSearchButton,button[type=submit][aria-label=Search],button[type=submit][aria-label=Buscar]'),
    media_result:media};
}"""

def _http_url(url):
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only HTTP(S) URLs without embedded credentials are supported.")
    return url

class BrowserSession:
    """All methods must run on the thread that owns Playwright."""
    def __init__(self, *, headless=False, channel="chrome", executable_path=None, timeout_ms=15000):
        self.headless, self.channel, self.executable_path = headless, channel, executable_path
        self.timeout_ms = timeout_ms
        self._pw = self._browser = self._context = self._page = None
        self._refs = {}
        self._snapshot_id = 0

    @property
    def active(self):
        return self._browser is not None and self._browser.is_connected()

    def _require(self):
        if not self.active or self._page is None or self._page.is_closed():
            raise RuntimeError("Browser not open; call browser_open first.")
        return self._page

    def _state(self):
        page = self._require()
        return {"url": page.url, "title": page.title()}

    def open(self, url):
        _http_url(url)
        if not self.active:
            from playwright.sync_api import sync_playwright
            self.close()
            self._pw = sync_playwright().start()
            kwargs = {"headless": self.headless, "timeout": self.timeout_ms}
            if self.executable_path:
                kwargs["executable_path"] = self.executable_path
            elif self.channel:
                kwargs["channel"] = self.channel
            try:
                self._browser = self._pw.chromium.launch(**kwargs)
                self._context = self._browser.new_context()
                self._page = self._context.new_page()
                self._page.set_default_timeout(self.timeout_ms)
            except Exception:
                self.close()
                raise
        return self.navigate(url)

    def navigate(self, url):
        page = self._require()
        self._refs.clear()
        resp = page.goto(_http_url(url), wait_until="domcontentloaded", timeout=self.timeout_ms)
        if resp and resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} at {page.url}")
        return self._state()

    def snapshot(self, query="", offset=0):
        page = self._require()
        self._refs.clear()
        self._snapshot_id += 1
        if offset < 0:
            raise ValueError("Snapshot offset must be non-negative.")
        first_video = None
        candidates = []
        needle = query.casefold().strip()
        handles = page.locator(_SELECTOR).element_handles()
        # DOM order; bounded scanning. The first video is independent of filtering.
        for handle in handles[:350]:
            try:
                info = handle.evaluate(_DESCRIBE)
                if info is None or info["type"].lower() == "password":
                    continue
                ref = f"s{self._snapshot_id}e{len(self._refs)+1}"
                self._refs[ref] = handle
                item = {"ref": ref, **{k:v for k,v in info.items() if v}}
                if info["media_result"] and first_video is None:
                    first_video = {"ref": ref, "href": info["href"], "name": info["name"]}
                searchable = " ".join(str(info.get(k, "")) for k in ("name", "role", "tag", "type", "href")).casefold()
                if not needle or needle in searchable:
                    candidates.append(item)
            except Exception:
                continue
        # Controls that enable interaction are far more useful than long menus.
        def priority(element):
            if element.get("search_field") or element.get("search_submit"):
                return -1
            if element.get("editable"):
                return 0
            if element.get("media_result"):
                return 1
            if element.get("tag") == "button" or element.get("role") == "button":
                return 2
            return 3
        candidates.sort(key=priority)
        elements = candidates[offset:offset+18]
        more = offset+len(elements) < len(candidates)
        text = page.locator("body").inner_text(timeout=self.timeout_ms)[:300]
        return {**self._state(), "first_video": first_video, "elements": elements,
                "text": text, "query": query, "more": more,
                "next_offset": offset+len(elements) if more else None,
                "truncated": len(handles)>350 or more}

    def _element(self, ref):
        handle = self._refs.get(ref)
        if handle is None:
            raise ValueError("Unknown/stale reference: call browser_snapshot again.")
        info = handle.evaluate(_DESCRIBE)
        if not info or info["type"].lower() == "password":
            raise ValueError("Element not visible or is a password field.")
        return handle, info

    def click(self, ref):
        page = self._require()
        handle, info = self._element(ref)
        old_pages = list(self._context.pages)
        before = page.url
        handle.click(timeout=self.timeout_ms)
        new_pages = [p for p in self._context.pages if p not in old_pages]
        if new_pages:
            self._page = new_pages[-1]
            self._page.set_default_timeout(self.timeout_ms)
        self._refs.clear()
        return {**self._state(), "before_url": before, "target": info, "ref": ref}

    def type_text(self, ref, text):
        self._require()
        handle, info = self._element(ref)
        if not info["editable"]:
            raise ValueError("The reference is not an editable field.")
        handle.fill(text, timeout=self.timeout_ms)
        actual = handle.evaluate("e => 'value' in e ? e.value : e.textContent")
        if actual != text:
            raise RuntimeError("The value read from the field differs from the requested value.")
        return {**self._state(), "ref": ref, "target": info, "value": actual}

    def press_key(self, ref, key):
        page = self._require()
        handle, info = self._element(ref)
        before = page.url
        handle.press(key, timeout=self.timeout_ms)
        self._refs.clear()
        return {**self._state(), "before_url": before, "target": info, "key": key, "ref": ref}

    def wait(self, milliseconds):
        if not 0 <= milliseconds <= 10000:
            raise ValueError("Wait must be between 0 and 10000 ms.")
        self._require().wait_for_timeout(milliseconds)
        return self._state()

    def media_status(self):
        page = self._require()
        # Compare actual playback positions of the same visible video element.
        handle = next((h for h in page.locator("video").element_handles() if h.is_visible()), None)
        if handle is None:
            return {**self._state(), "playing": False, "reason": "No visible video"}
        js = "e => ({time:e.currentTime, paused:e.paused, ended:e.ended, ready:e.readyState, src:e.currentSrc})"
        ad = page.locator("#movie_player.ad-showing, #movie_player.ad-interrupting")
        was_ad = ad.count() > 0
        start = handle.evaluate(js)
        page.wait_for_timeout(1200)
        end = handle.evaluate(js)
        is_ad = was_ad or ad.count() > 0
        playing = (not is_ad and not start["paused"] and not end["paused"] and not end["ended"] and
                   end["ready"] >= 2 and bool(start["src"]) and start["src"] == end["src"] and
                   end["time"] - start["time"] >= .2)
        return {**self._state(), "playing": playing, "start_time": start["time"],
                "end_time": end["time"], "paused": end["paused"], "ad_detected": is_ad}

    def close(self):
        self._refs.clear()
        # Close only the browser created by this session, never the user's Chrome.
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            self._browser = self._context = self._page = None
            if self._pw is not None:
                try:
                    self._pw.stop()
                finally:
                    self._pw = None
        return {"closed": True}
