"""Learn a bounded form procedure from observed actions, never from model text."""
from dataclasses import dataclass
import json
import re
from urllib.parse import urlparse, parse_qs

from langchain_core.messages import ToolMessage
from core.browser_contract import browser_evidence, verify_browser, _same_video


@dataclass(frozen=True)
class Search:
    site: str
    term: str
    play: bool

    @property
    def key(self):
        return "search." + self.site.lower()

    @property
    def goal(self):
        return "first_video" if self.play else "search"

    def allows(self, url):
        u = urlparse(url)
        return (u.scheme == "https" and u.hostname in SITES[self.site] and
                u.port in (None,443) and not u.username and not u.password)

    def results(self, url):
        u = urlparse(url)
        if not self.allows(url):
            return False
        path, key = ("/results","search_query") if self.site == "YouTube" else ("/search","q")
        return u.path == path and parse_qs(u.query).get(key) == [self.term]


SITES = {"YouTube": ("www.youtube.com","youtube.com","m.youtube.com"),
         "Google": ("www.google.com","google.com","www.google.es","google.es")}

# Full matches only. Extra objectives, negatives and ambiguous requests stay with the agent.
_PREFIX = r"(?:(?:abre (?:google )?chrome[ ,]+)(?:y )?)?"
_SITE = r"(?P<site>youtube|google)"
_TERM = r'(?P<term>["«“][^"»”\n]{1,140}["»”]|[\w][\w +#\-]{0,139}?)'
_PLAY = (r"(?P<play>(?:,\s*| y )reproduce el primer v[ií]deo(?: de los resultados)?"
         r"(?: y comprueba que se est[áa] reproduciendo)?)?")
_PATTERNS = [
    re.compile(_PREFIX + body + _PLAY + r"[.!]?", re.I) for body in (
        r"(?:entra en|abre|ve a) " + _SITE + r"(?:,\s*| y )busca " + _TERM,
        r"(?:entra en|abre|ve a) " + _SITE + r"(?:,\s*| y )escribe " + _TERM +
        r" en (?:el buscador|la barra de b[uú]squeda|el campo de b[uú]squeda)",
        r"busca (?:un v[ií]deo de )?" + _TERM + r" en " + _SITE,
        r"busca en " + _SITE + r" " + _TERM,
    )
]


def parse_search(task):
    text = task.strip()
    if len(text) > 500 or "\n" in text or "\r" in text:
        return None
    for pattern in _PATTERNS:
        m = pattern.fullmatch(text)
        if not m:
            continue
        term = m["term"]
        if term[0] not in '"«“' and re.search(
            r"\b(?:y|luego|despu[eé]s|sin|pero|excepto|no|antes|para|tambi[eé]n|"
            r"env[ií]a|guarda|descarga|reproduce|abre|borra|suscr[ií]bete)\b", term,re.I):
            return None
        site = next(k for k in SITES if k.lower() == m["site"].lower())
        if m["play"] and site != "YouTube":
            return None
        term = term.strip('"«»“” ').strip()
        if term:
            return Search(site,term,bool(m["play"]))
    return None


def recipe(submit, play):
    steps = ["browser_open","browser_snapshot","browser_type",submit,"browser_snapshot"]
    if play:
        steps.extend(["browser_click","browser_media_status"])
    return {"steps":steps, "parameter":"term", "field":"search", "schema":1}


def from_trace(intent, messages):
    """Compile only successful, in-order, supported actions into a template."""
    typed = submitted = first = chosen = None
    opened = results = played = False
    for name,b in browser_evidence(messages):
        url = b.get("url","")
        if not intent.allows(url):
            return {}
        if name in ("browser_open","browser_navigate"):
            opened = urlparse(url).path in ("","/")
            typed = submitted = first = chosen = None
            results = played = False
        elif opened and name == "browser_type":
            if not b.get("target",{}).get("search_field") or b.get("value") != intent.term:
                return {}
            typed = b.get("ref")
            submitted = first = chosen = None
            results = played = False
        elif typed and name=="browser_press_key" and b.get("key")=="Enter":
            if b.get("ref")==typed or b.get("target",{}).get("search_field"):
                submitted = name
        elif typed and not submitted and name=="browser_click" and b.get("target",{}).get("search_submit"):
            submitted = name
        elif submitted and name=="browser_snapshot" and intent.results(url):
            results = True
            first = b.get("first_video")
        elif results and name=="browser_click":
            target = b.get("target",{})
            if target.get("media_result"):
                if not first or not _same_video(first.get("href"),target.get("href")):
                    return {}
                chosen = first
                played = False
        elif chosen and name=="browser_media_status":
            played = (b.get("playing") is True and not b.get("ad_detected")
                      and _same_video(url,chosen["href"]))
    if not results or (intent.play and not played):
        return {}
    recipes = {"search":recipe(submitted,False)}
    if intent.play:
        recipes["first_video"] = recipe(submitted,True)
    return recipes


def replay(intent, stored, config):
    """Re-resolve every reference. Stored data cannot specify arbitrary tools or URLs."""
    from tools.browser import BROWSER_TOOLS
    tools = {t.name:t for t in BROWSER_TOOLS}
    choices = ("browser_press_key","browser_click")
    submit = next((name for name in choices if stored == recipe(name,intent.play)),None)
    if not submit:
        raise ValueError("Formato de procedimiento desconocido")
    messages = []

    def call(name, **args):
        raw = tools[name].invoke(args,config=config)
        if not isinstance(raw,str) or raw.startswith("ERROR"):
            raise RuntimeError(f"Falló {name}")
        data = json.loads(raw)
        if data.get("ok") is not True or not intent.allows(data.get("url","")):
            raise RuntimeError("Página inesperada o consentimiento pendiente")
        messages.append(ToolMessage(content=raw,name=name,tool_call_id=str(len(messages))))
        return data

    def snapshot_until(predicate):
        for i in range(5):
            if i:
                call("browser_wait",milliseconds=650)
            page = call("browser_snapshot")
            if predicate(page):
                return page
        raise RuntimeError("No se encontró el campo o el resultado esperado")

    def field(page):
        return next((e for e in page["elements"] if e.get("search_field")),None)

    call("browser_open",url="https://"+SITES[intent.site][0]+"/")
    ref = field(snapshot_until(field))["ref"]
    typed = call("browser_type",ref=ref,text=intent.term)
    if typed.get("value") != intent.term or not typed.get("target",{}).get("search_field"):
        raise RuntimeError("No se confirmó la escritura en el buscador")
    if submit == "browser_press_key":
        call(submit,ref=ref,key="Enter")
    else:
        def button(page):
            return next((e for e in page["elements"] if e.get("search_submit")),None)
        call(submit,ref=button(snapshot_until(button))["ref"])
    page = snapshot_until(lambda p:intent.results(p["url"]) and (not intent.play or p.get("first_video")))
    if intent.play:
        first = page["first_video"]
        href = first["href"]
        if not intent.allows(href) or urlparse(href).path != "/watch" or not parse_qs(urlparse(href).query).get("v"):
            raise RuntimeError("El primer vídeo carece de un destino válido")
        call("browser_click",ref=first["ref"])
        for i in range(6):
            if i:
                call("browser_wait",milliseconds=1000)
            media = call("browser_media_status")
            if media.get("playing") and not media.get("ad_detected") and _same_video(media["url"],href):
                break
    canonical = f'Busca en {intent.site} "{intent.term}"' + (", reproduce el primer vídeo" if intent.play else "")
    verdict, summary = verify_browser(canonical,messages)
    if verdict != "verified" or from_trace(intent,messages).get(intent.goal) != stored:
        raise RuntimeError("Falta evidencia para verificar el resultado")
    return summary
