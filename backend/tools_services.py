"""One-call tools for Gmail, WhatsApp Web and Instagram.

Each tool does a whole job (navigate, wait, extract / act, verify) in a single round-trip so the agent does not
spend several LLM calls clicking around. They drive the persistent automation browser, so the user signs in
once (WhatsApp: scan the QR once) and the session is kept in data/browser_profile.

All selectors are best-effort: these sites change their markup. Every tool therefore reports honestly when it cannot
find what it expects instead of pretending to succeed. Anything that sends a message is risk-gated.
"""
from __future__ import annotations

import asyncio
import re
import urllib.parse
from typing import Any, Dict, List, Optional

from backend.tools_browser import _preview, tab_for
from backend.tools_registry import ToolOutput, tool

GMAIL_HOST = "mail.google.com"
WA_HOST = "web.whatsapp.com"
IG_HOST = "instagram.com"

NEEDS_LOGIN = "{svc} is not signed in. Sign in once in the Ultron browser window (it is remembered afterwards), then ask again."


def _clip(s: Any, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _lim(a: Dict[str, Any], key: str, default: int, hi: int) -> int:
    try:
        return max(1, min(int(a.get(key, default)), hi))
    except (TypeError, ValueError):
        return default


async def _wait_any(p, selectors: List[str], timeout_ms: int) -> Optional[str]:
    """Return the first selector that appears, or None."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_ms / 1000
    while loop.time() < deadline:
        for sel in selectors:
            try:
                if await p.locator(sel).count():
                    return sel
            except Exception:
                return None
        await asyncio.sleep(0.12)
    return None


async def _type_multiline(p, text: str):
    lines = text.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if line:
            await p.keyboard.insert_text(line)
        if i < len(lines) - 1:
            await p.keyboard.press("Shift+Enter")


# ---------------------------------------------------------------- Gmail

def _gmail_signed_out(p) -> bool:
    host = urllib.parse.urlsplit(p.url).hostname or ""
    return host == "accounts.google.com" or "ServiceLogin" in p.url or "/signin" in p.url


GMAIL_ROWS_JS = """(limit) => {
  const rows = [...document.querySelectorAll('tr.zA')].slice(0, limit);
  return rows.map((r, i) => ({
    n: i + 1,
    unread: r.classList.contains('zE'),
    sender: (r.querySelector('.yW span[email], .yW span, .yX') || {}).innerText || '',
    subject: (r.querySelector('.bog, .bqe') || {}).innerText || '',
    snippet: ((r.querySelector('.y2') || {}).innerText || '').replace(/^\\s*-\\s*/, ''),
    time: (r.querySelector('.xW, .xW span') || {}).innerText || ''
  }));
}"""


@tool("gmail_inbox", '{"query": "is:unread (optional Gmail search)", "limit": 8}',
      "Read the Gmail inbox in ONE call: newest messages (sender, subject, preview, unread flag). "
      "Use query for Gmail search syntax, e.g. 'is:unread', 'from:amazon', 'in:sent'.",
      group="services", timeout=45, readonly=True)
async def gmail_inbox(a):
    limit = _lim(a, "limit", 8, 25)
    q = str(a.get("query") or "").strip()
    frag = "#search/" + urllib.parse.quote(q) if q else "#inbox"
    p, created = await tab_for(GMAIL_HOST, f"https://{GMAIL_HOST}/mail/u/0/{frag}")
    if not created:
        await p.goto(f"https://{GMAIL_HOST}/mail/u/0/{frag}", wait_until="domcontentloaded", timeout=25000)
        await asyncio.sleep(0.8)  # Gmail swaps the list in place on a hash change
    found = await _wait_any(p, ["tr.zA", "div.aRu", "td.TC"], 12000)
    if _gmail_signed_out(p) or await p.locator("input[type=email], input#identifierId").count():
        return ToolOutput(NEEDS_LOGIN.format(svc="Gmail"), image_b64=await _preview(p), ok=False)
    if found is None:
        return ToolOutput("Gmail did not show a message list in time.", image_b64=await _preview(p), ok=False)
    rows = await p.evaluate(GMAIL_ROWS_JS, limit)
    if not rows:
        what = f"matching '{q}'" if q else "in the inbox"
        return ToolOutput(f"No messages {what}.", speech=f"No messages {what}.")
    lines = [f"{r['n']}. {'● ' if r['unread'] else ''}{_clip(r['sender'], 30)} — {_clip(r['subject'], 80)} — "
             f"{_clip(r['snippet'], 90)} ({_clip(r['time'], 14)})" for r in rows]
    unread = sum(1 for r in rows if r["unread"])
    speech = f"You have {len(rows)} messages{', ' + str(unread) + ' unread' if unread else ''}. " + \
             "; ".join(f"{_clip(r['sender'], 24)}: {_clip(r['subject'], 50)}" for r in rows[:3]) + "."
    return ToolOutput("GMAIL (● = unread):\n" + "\n".join(lines), speech=speech)


GMAIL_BODY_JS = """() => {
  const t = s => ((document.querySelector(s) || {}).innerText || '').trim();
  const bodies = [...document.querySelectorAll('div.a3s')].map(e => e.innerText.trim()).filter(Boolean);
  return { subject: t('h2.hP'), sender: t('span.gD'), date: t('span.g3'), body: bodies.slice(-1)[0] || '' };
}"""


@tool("gmail_read", '{"n": 1}',
      "Open the n-th message of the list from the last gmail_inbox and return its full text.",
      group="services", timeout=40, readonly=True)
async def gmail_read(a):
    n = _lim(a, "n", 1, 25)
    p, _ = await tab_for(GMAIL_HOST, f"https://{GMAIL_HOST}/mail/u/0/#inbox")
    if _gmail_signed_out(p):
        return ToolOutput(NEEDS_LOGIN.format(svc="Gmail"), ok=False)
    if await _wait_any(p, ["tr.zA"], 8000) is None:
        return ToolOutput("The message list is not showing; run gmail_inbox first.", image_b64=await _preview(p), ok=False)
    try:
        await p.locator("tr.zA").nth(n - 1).click(timeout=5000)
    except Exception:
        return ToolOutput(f"There is no message number {n} in the list.", ok=False)
    await _wait_any(p, ["h2.hP", "div.a3s"], 8000)
    d = await p.evaluate(GMAIL_BODY_JS)
    if not d["subject"] and not d["body"]:
        return ToolOutput("Could not read that message.", image_b64=await _preview(p), ok=False)
    text = f"From: {d['sender']}\nSubject: {d['subject']}\nDate: {d['date']}\n\n{_clip(d['body'], 3000)}"
    return ToolOutput(text, speech=f"{_clip(d['sender'], 30)}: {_clip(d['subject'], 60)}. {_clip(d['body'], 200)}")


def _risk_gmail_send(a):
    return f"Send an email to {a.get('to') or '?'} with subject '{_clip(a.get('subject'), 60)}'."


@tool("gmail_send", '{"to": "name@example.com", "subject": "...", "body": "..."}',
      "Compose and send an email from the signed-in Gmail account in one call (needs approval).",
      group="services", timeout=60, risk=_risk_gmail_send)
async def gmail_send(a):
    to = str(a.get("to") or "").strip()
    if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+", to):
        return ToolOutput(f"'{to}' is not a valid email address.", ok=False)
    q = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to, "su": str(a.get("subject") or ""),
                                "body": str(a.get("body") or "")}, quote_via=urllib.parse.quote)
    p, _ = await tab_for(GMAIL_HOST, f"https://{GMAIL_HOST}/mail/?{q}", navigate=True)
    if _gmail_signed_out(p):
        return ToolOutput(NEEDS_LOGIN.format(svc="Gmail"), ok=False)
    send_sel = 'div[role="button"][aria-label^="Send"], div[role="button"][data-tooltip^="Send"]'
    if await _wait_any(p, [send_sel], 15000) is None:
        return ToolOutput("The Gmail compose window did not open.", image_b64=await _preview(p), ok=False)
    try:
        await p.locator(send_sel).first.click(timeout=4000)
    except Exception:
        await p.keyboard.press("Control+Enter")
    sent = await _wait_any(p, ["text=Message sent", "span.bAo:has-text('Message sent')"], 8000)
    gone = await p.locator(send_sel).count() == 0
    if sent or gone:
        return ToolOutput(f"Email sent to {to}.", speech=f"Email sent to {to}.")
    return ToolOutput("I clicked Send but Gmail did not confirm. Check the Sent folder before retrying.",
                      image_b64=await _preview(p), ok=False)


# ---------------------------------------------------------------- WhatsApp Web

WA_READY = ["#pane-side", "div[data-testid='chat-list']"]
WA_QR = ["canvas[aria-label*='QR' i]", "div[data-ref]", "[data-testid='qrcode']"]


async def _wa_open(url: str):
    p, created = await tab_for(WA_HOST, url, navigate=bool(url) and "/send" in url)
    which = await _wait_any(p, WA_READY + WA_QR, 20000)
    if which in WA_QR:
        return p, ToolOutput("WhatsApp Web shows a QR code. Scan it once with your phone "
                             "(WhatsApp → Linked devices), then ask again.", image_b64=await _preview(p), ok=False)
    if which is None:
        return p, ToolOutput("WhatsApp Web did not finish loading.", image_b64=await _preview(p), ok=False)
    return p, None


WA_CHATS_JS = """(limit) => {
  const rows = [...document.querySelectorAll('#pane-side [role="listitem"], #pane-side [role="row"]')].slice(0, limit);
  return rows.map(r => {
    const spans = [...r.querySelectorAll('span[title], span[dir="auto"]')];
    const title = ((r.querySelector('span[title]') || spans[0] || {}).innerText || '').trim();
    const badge = r.querySelector('span[aria-label*="unread" i]');
    const texts = [...r.querySelectorAll('span[dir="auto"], span[dir="ltr"]')].map(s => s.innerText.trim()).filter(Boolean);
    return { title, unread: badge ? (badge.innerText.trim() || '1') : '', last: texts[texts.length - 1] || '', time: texts.length > 1 ? texts[1] : '' };
  }).filter(r => r.title);
}"""


@tool("whatsapp_unread", '{"limit": 10, "only_unread": true}',
      "List WhatsApp Web chats (who wrote, last message, unread count) in ONE call.",
      group="services", timeout=45, readonly=True)
async def whatsapp_unread(a):
    p, err = await _wa_open(f"https://{WA_HOST}/")
    if err:
        return err
    chats = await p.evaluate(WA_CHATS_JS, 40)
    only = a.get("only_unread", True) not in (False, "false", "0", 0)
    if only:
        chats = [c for c in chats if c["unread"]]
    chats = chats[: _lim(a, "limit", 10, 30)]
    if not chats:
        msg = "No unread WhatsApp chats." if only else "No chats found."
        return ToolOutput(msg, speech=msg)
    lines = [f"{c['title']}" + (f" [{c['unread']} unread]" if c["unread"] else "") + f": {_clip(c['last'], 100)}" for c in chats]
    speech = f"{len(chats)} WhatsApp chats. " + "; ".join(f"{_clip(c['title'], 24)}: {_clip(c['last'], 50)}" for c in chats[:3]) + "."
    return ToolOutput("WHATSAPP:\n" + "\n".join(lines), speech=speech)


WA_MSGS_JS = """(limit) => {
  const nodes = [...document.querySelectorAll('div[data-pre-plain-text]')].slice(-limit);
  return nodes.map(n => ({ meta: n.getAttribute('data-pre-plain-text') || '',
                           text: (n.querySelector('span.selectable-text, span[dir]') || n).innerText.trim() }));
}"""


async def _wa_open_chat(p, name: str) -> Optional[ToolOutput]:
    box = p.locator("#side div[contenteditable='true'], div[role='textbox'][aria-label*='Search' i]").first
    try:
        await box.click(timeout=5000)
        await p.keyboard.press("Control+A")
        await p.keyboard.insert_text(name)
    except Exception:
        return ToolOutput("Could not reach the WhatsApp search box.", image_b64=await _preview(p), ok=False)
    await asyncio.sleep(0.9)
    await p.keyboard.press("Enter")
    await _wait_any(p, ["#main header", "div[data-testid='conversation-header']"], 6000)
    header = ""
    try:
        header = (await p.locator("#main header span[title], #main header span[dir='auto']").first.inner_text(timeout=3000)).strip()
    except Exception:
        pass
    if not header or name.lower().split()[0] not in header.lower():
        return ToolOutput(f"No WhatsApp chat matching '{name}' (opened '{header or 'nothing'}'). Nothing was sent.",
                          image_b64=await _preview(p), ok=False)
    return None


@tool("whatsapp_read", '{"contact": "<name>", "limit": 8}',
      "Open one WhatsApp chat by contact name and return its latest messages.",
      group="services", timeout=45, readonly=True)
async def whatsapp_read(a):
    name = str(a.get("contact") or a.get("name") or "").strip()
    if not name:
        return ToolOutput("Which contact?", ok=False)
    p, err = await _wa_open(f"https://{WA_HOST}/")
    if err:
        return err
    err = await _wa_open_chat(p, name)
    if err:
        return err
    await asyncio.sleep(0.4)
    msgs = await p.evaluate(WA_MSGS_JS, _lim(a, "limit", 8, 30))
    if not msgs:
        return ToolOutput("The chat is open but I could not read any messages.", image_b64=await _preview(p), ok=False)
    lines = [f"{m['meta'].strip()} {_clip(m['text'], 300)}" for m in msgs]
    return ToolOutput(f"WHATSAPP chat with {name}:\n" + "\n".join(lines),
                      speech=f"Latest from {name}: {_clip(msgs[-1]['text'], 200)}")


def _risk_wa(a):
    return f"Send WhatsApp message to {a.get('contact') or a.get('phone') or '?'}: \"{_clip(a.get('text'), 80)}\"."


@tool("whatsapp_send", '{"contact": "<name>", "phone": "<digits with country code, optional>", "text": "..."}',
      "Send a WhatsApp Web message in one call. Use phone (e.g. 919876543210) when known, otherwise contact name "
      "(needs approval; aborts if the opened chat does not match the name).",
      group="services", timeout=70, risk=_risk_wa)
async def whatsapp_send(a):
    text = str(a.get("text") or a.get("message") or "").strip()
    if not text:
        return ToolOutput("Nothing to send.", ok=False)
    phone = re.sub(r"\D", "", str(a.get("phone") or ""))
    name = str(a.get("contact") or a.get("name") or "").strip()
    if not phone and not name:
        return ToolOutput("Who should I send it to?", ok=False)
    if phone and not 7 <= len(phone) <= 15:
        return ToolOutput(f"'{a.get('phone')}' is not a valid phone number (use digits with country code).", ok=False)
    if phone:
        p, err = await _wa_open(f"https://{WA_HOST}/send?phone={phone}")
        who = f"+{phone}"
    else:
        p, err = await _wa_open(f"https://{WA_HOST}/")
        who = name
    if err:
        return err
    if phone:
        await _wait_any(p, ["#main footer div[contenteditable='true']"], 12000)
        if await p.locator("div[role='dialog'], div[data-animate-modal-popup]").filter(has_text=re.compile("invalid|not on WhatsApp", re.I)).count():
            return ToolOutput(f"+{phone} is not on WhatsApp.", image_b64=await _preview(p), ok=False)
    else:
        err = await _wa_open_chat(p, name)
        if err:
            return err
    composer = p.locator("#main footer div[contenteditable='true'], footer div[role='textbox']").first
    try:
        await composer.click(timeout=8000)
    except Exception:
        return ToolOutput("The WhatsApp message box did not appear.", image_b64=await _preview(p), ok=False)
    await _type_multiline(p, text)
    await p.keyboard.press("Enter")
    await asyncio.sleep(0.5)
    leftover = ""
    try:
        leftover = (await composer.inner_text(timeout=1500)).strip()
    except Exception:
        pass
    if leftover:
        return ToolOutput("The text is still in the box, so it was probably not sent.", image_b64=await _preview(p), ok=False)
    return ToolOutput(f"WhatsApp message sent to {who}.", speech=f"Sent to {who}.")


# ---------------------------------------------------------------- Instagram

def _ig_signed_out(p) -> bool:
    return "/accounts/login" in p.url or "/accounts/emailsignup" in p.url


IG_THREADS_JS = """(limit) => {
  const links = [...document.querySelectorAll('a[href^="/direct/t/"]')].slice(0, limit);
  return links.map(a => {
    const parts = [...a.querySelectorAll('span')].map(s => s.innerText.trim()).filter(Boolean);
    const uniq = parts.filter((t, i) => parts.indexOf(t) === i);
    return { name: uniq[0] || '', last: uniq[1] || '', unread: !!a.querySelector('[aria-label*="nread"]') || getComputedStyle(a.querySelector('span') || a).fontWeight >= 600 };
  });
}"""


@tool("instagram_inbox", '{"limit": 8}',
      "Read the Instagram direct-message inbox (who wrote, last message) in ONE call.",
      group="services", timeout=45, readonly=True)
async def instagram_inbox(a):
    p, _ = await tab_for(IG_HOST, f"https://www.{IG_HOST}/direct/inbox/", navigate=True)
    if _ig_signed_out(p):
        return ToolOutput(NEEDS_LOGIN.format(svc="Instagram"), image_b64=await _preview(p), ok=False)
    # a "turn on notifications" interstitial often shows up here
    try:
        await p.get_by_role("button", name=re.compile("^(Not Now|Not now)$")).first.click(timeout=1500)
    except Exception:
        pass
    if await _wait_any(p, ['a[href^="/direct/t/"]'], 12000) is None:
        return ToolOutput("No Instagram conversations were visible.", image_b64=await _preview(p), ok=False)
    rows = [r for r in await p.evaluate(IG_THREADS_JS, _lim(a, "limit", 8, 25)) if r["name"]]
    lines = [f"{r['name']}: {_clip(r['last'], 100)}" for r in rows]
    speech = f"{len(rows)} Instagram chats. " + "; ".join(f"{_clip(r['name'], 24)}: {_clip(r['last'], 50)}" for r in rows[:3]) + "."
    return ToolOutput("INSTAGRAM DMs:\n" + "\n".join(lines), speech=speech)


def _risk_ig_dm(a):
    return f"Send Instagram DM to @{str(a.get('username') or '?').lstrip('@')}: \"{_clip(a.get('text'), 80)}\"."


@tool("instagram_dm", '{"username": "<instagram handle>", "text": "..."}',
      "Send an Instagram direct message to a username in one call (needs approval).",
      group="services", timeout=70, risk=_risk_ig_dm)
async def instagram_dm(a):
    user = str(a.get("username") or a.get("user") or "").strip().lstrip("@")
    text = str(a.get("text") or a.get("message") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", user):
        return ToolOutput(f"'{user}' is not a valid Instagram username.", ok=False)
    if not text:
        return ToolOutput("Nothing to send.", ok=False)
    p, _ = await tab_for(IG_HOST, f"https://www.{IG_HOST}/{user}/", navigate=True)
    if _ig_signed_out(p):
        return ToolOutput(NEEDS_LOGIN.format(svc="Instagram"), image_b64=await _preview(p), ok=False)
    msg_btn = p.get_by_role("button", name=re.compile("^Message$")).first
    try:
        await msg_btn.click(timeout=10000)
    except Exception:
        return ToolOutput(f"Could not find a Message button on @{user}'s profile.", image_b64=await _preview(p), ok=False)
    box = p.locator("div[role='textbox'][aria-label*='Message' i], div[contenteditable='true'][role='textbox']").first
    try:
        await box.click(timeout=10000)
    except Exception:
        return ToolOutput("The Instagram message box did not open.", image_b64=await _preview(p), ok=False)
    await _type_multiline(p, text)
    await p.keyboard.press("Enter")
    await asyncio.sleep(0.6)
    try:
        leftover = (await box.inner_text(timeout=1500)).strip()
    except Exception:
        leftover = ""
    if leftover:
        return ToolOutput("The text is still in the box, so it was probably not sent.", image_b64=await _preview(p), ok=False)
    return ToolOutput(f"Instagram message sent to @{user}.", speech=f"Sent to {user}.")


IG_PAGES = {"feed": "", "home": "", "reels": "reels/", "explore": "explore/", "notifications": "", "messages": "direct/inbox/",
            "inbox": "direct/inbox/"}


@tool("instagram_open", '{"page": "feed|reels|explore|messages|<username>"}',
      "Open an Instagram page (feed, reels, explore, messages, or a profile username) in the Ultron browser.",
      group="services", timeout=40, readonly=True)
async def instagram_open(a):
    target = str(a.get("page") or a.get("username") or "feed").strip().lstrip("@").lower()
    if target in IG_PAGES:
        path = IG_PAGES[target]
    elif re.fullmatch(r"[a-z0-9._]{1,30}", target):
        path = target + "/"
    else:
        return ToolOutput(f"Unknown Instagram page '{target}'.", ok=False)
    p, _ = await tab_for(IG_HOST, f"https://www.{IG_HOST}/{path}", navigate=True)
    if _ig_signed_out(p):
        return ToolOutput(NEEDS_LOGIN.format(svc="Instagram"), image_b64=await _preview(p), ok=False)
    return ToolOutput(f"Opened Instagram {target}.", image_b64=await _preview(p), speech=f"Opened Instagram {target}.")
