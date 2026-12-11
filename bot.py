import os, time, html, logging, re
from datetime import datetime, timezone, timedelta
from urllib.parse import quote
import requests, feedparser

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("web3bot")
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
URL = os.environ["SUPABASE_URL"].rstrip("/")
KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
AI_KEY = os.getenv("AI_API_KEY", "")
AI_URL = os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "openai/gpt-oss-120b")
TG = f"https://api.telegram.org/bot{TOKEN}"
REST = URL + "/rest/v1"
H = {"apikey": KEY, "Authorization": "Bearer " + KEY, "Content-Type": "application/json"}
CATS = ["bitcoin","ethereum","defi","ai","regulation","security","markets","web3"]
FEEDS = ["https://www.coindesk.com/arc/outboundfeeds/rss/","https://cointelegraph.com/rss",
"https://decrypt.co/feed","https://www.theblock.co/rss.xml","https://bitcoinmagazine.com/.rss/full/",
"https://blockworks.co/feed","https://cryptoslate.com/feed/"]
URGENT = ("hack","exploit","attack","etf approved","sec","ban","lawsuit","liquidation","depeg","breach","urgent","approved")

def db(method, table, params=None, body=None, prefer=None):
    h = dict(H)
    if prefer: h["Prefer"] = prefer
    r = requests.request(method, REST+"/"+table, params=params, json=body, headers=h, timeout=25)
    if r.status_code >= 400: raise RuntimeError(f"{table}: {r.status_code} {r.text[:300]}")
    return r.json() if r.text else []

def tg(method, body=None):
    # Telegram may reset idle/short-lived connections; retry transient network errors.
    last_error = None
    for attempt in range(3):
        try:
            r = requests.post(TG+"/"+method, json=body or {}, timeout=25)
            r.raise_for_status()
            d = r.json()
            if not d.get("ok"):
                raise RuntimeError(str(d))
            return d.get("result")
        except requests.exceptions.RequestException as e:
            last_error = e
            if attempt < 2:
                wait = 2 ** (attempt + 1)
                log.warning("Telegram network error on %s (attempt %s/3): %s; retrying in %ss", method, attempt + 1, e, wait)
                time.sleep(wait)
    raise last_error

def upsert(table, body):
    db("POST", table, body=body, prefer="resolution=merge-duplicates,return=minimal")

def user(uid):
    rows=db("GET","users",{"telegram_id":f"eq.{uid}","select":"*","limit":"1"})
    if not rows: upsert("users",{"telegram_id":uid,"language":"fr"}); return {"language":"fr"}
    return rows[0]

def state(uid, value=None):
    if value is not None: upsert("bot_state",{"telegram_id":uid,"state":value}); return
    rows=db("GET","bot_state",{"telegram_id":f"eq.{uid}","select":"state","limit":"1"})
    return rows[0]["state"] if rows else ""

def menu(uid, chat):
    en=user(uid).get("language")=="en"
    txt="🌐 <b>Web3 News Bot</b>\nChoose an action:" if en else "🌐 <b>Bot d’actualités Web3</b>\nChoisis une action :"
    kb=[[{"text":"➕ Add a channel" if en else "➕ Ajouter un canal","callback_data":"add"}],
        [{"text":"📋 My channels" if en else "📋 Mes canaux","callback_data":"list"}],
        [{"text":"🌍 Language" if en else "🌍 Langue","callback_data":"language"}],
        [{"text":"ℹ️ Help" if en else "ℹ️ Aide","callback_data":"help"}]]
    tg("sendMessage",{"chat_id":chat,"text":txt,"parse_mode":"HTML","reply_markup":{"inline_keyboard":kb}})

def channels(uid):
    return db("GET","channels",{"owner_telegram_id":f"eq.{uid}","select":"*","order":"id.asc"})

def channel(cid):
    a=db("GET","channels",{"id":f"eq.{cid}","select":"*","limit":"1"})
    return a[0] if a else None

def patch_channel(cid, body):
    db("PATCH","channels",{"id":f"eq.{cid}"},body,"return=minimal")

def msg(chat, text, keyboard=None):
    p={"chat_id":chat,"text":text,"parse_mode":"HTML","disable_web_page_preview":True}
    if keyboard:p["reply_markup"]={"inline_keyboard":keyboard}
    tg("sendMessage",p)

def on_message(m):
    uid=m.get("from",{}).get("id"); chat=m.get("chat",{}).get("id"); text=(m.get("text") or "").strip()
    if not uid or not chat:return
    lang=user(uid).get("language","fr")
    if text.startswith(("/start","/menu")): state(uid,""); menu(uid,chat); return
    if text.startswith("/help"):
        msg(chat,"Ajoute le bot comme administrateur du canal, puis utilise « Ajouter un canal »." if lang=="fr" else "Make the bot a channel admin, then choose Add a channel."); return
    s=state(uid)
    if s=="add_channel":
        try:
            info=tg("getChat",{"chat_id":text}); me=tg("getMe")
            member=tg("getChatMember",{"chat_id":info["id"],"user_id":me["id"]})
            if member.get("status") not in ("administrator","creator") or not member.get("can_post_messages",True):
                raise ValueError("Bot needs admin/post permission")
            upsert("channels",{"chat_id":str(info["id"]),"title":info.get("title",text),"owner_telegram_id":uid,
                "language":lang,"interval_minutes":90,"daily_limit":10,"urgent_enabled":True,"paused":False,"categories":CATS})
            state(uid,""); msg(chat,"✅ Canal ajouté." if lang=="fr" else "✅ Channel added."); menu(uid,chat)
        except Exception as e:
            log.warning("add channel: %s",e)
            msg(chat,"Ajout impossible. Vérifie le nom du canal et les droits administrateur du bot." if lang=="fr" else "Could not add it. Check channel name and bot admin permissions.")
        return
    if s.startswith(("interval:","limit:")):
        try:
            kind,cid=s.split(":"); cid=int(cid); ch=channel(cid); n=int(text)
            if not ch or ch["owner_telegram_id"]!=uid: raise ValueError()
            if kind=="interval":
                if not 30<=n<=1440: raise ValueError()
                patch_channel(cid,{"interval_minutes":n})
            else:
                if not 1<=n<=30: raise ValueError()
                patch_channel(cid,{"daily_limit":n})
            state(uid,""); msg(chat,"✅ Paramètre mis à jour." if lang=="fr" else "✅ Setting updated."); menu(uid,chat)
        except Exception: msg(chat,"Valeur invalide. Réessaie." if lang=="fr" else "Invalid value. Try again.")

def on_callback(q):
    uid=q.get("from",{}).get("id"); chat=q.get("message",{}).get("chat",{}).get("id"); data=q.get("data","")
    if not uid or not chat:return
    lang=user(uid).get("language","fr")
    try: tg("answerCallbackQuery",{"callback_query_id":q["id"]})
    except Exception: pass
    if data=="add":
        state(uid,"add_channel"); msg(chat,"Envoie @nom_du_canal ou son ID numérique. Le bot doit être administrateur." if lang=="fr" else "Send @channelname or numeric ID. Bot must be an administrator.")
    elif data=="language":
        msg(chat,"Choisis ta langue / Choose your language:",[[{"text":"🇫🇷 Français","callback_data":"lang:fr"},{"text":"🇬🇧 English","callback_data":"lang:en"}]])
    elif data.startswith("lang:"):
        upsert("users",{"telegram_id":uid,"language":data.split(":")[1]}); menu(uid,chat)
    elif data=="help":
        msg(chat,"1. Ajoute le bot comme administrateur.\n2. Ajoute le canal dans le menu.\n3. Configure les paramètres." if lang=="fr" else "1. Add bot as admin.\n2. Add the channel from the menu.\n3. Configure settings.")
    elif data=="list":
        rows=channels(uid)
        if not rows: msg(chat,"Aucun canal configuré." if lang=="fr" else "No channels yet."); return
        for c in rows:
            paused=c["paused"]; title=html.escape(c.get("title") or c["chat_id"])
            kb=[[{"text":"Reprendre" if paused else "Pause","callback_data":f"toggle:{c['id']}"},
                 {"text":"Intervalle","callback_data":f"interval:{c['id']}"},
                 {"text":"Limite/j","callback_data":f"limit:{c['id']}"}],
                [{"text":"Alertes ON/OFF","callback_data":f"urgent:{c['id']}"},
                 {"text":"Supprimer","callback_data":f"delete:{c['id']}"}]]
            msg(chat,f"<b>{title}</b>\n{'⏸️ Pause' if paused else '▶️ Actif'} · {c['interval_minutes']} min · {c['daily_limit']}/jour",kb)
    elif ":" in data:
        action,raw=data.split(":",1)
        try:
            cid=int(raw); c=channel(cid)
            if not c or c["owner_telegram_id"]!=uid:return
            if action=="toggle": patch_channel(cid,{"paused":not c["paused"]})
            elif action=="urgent": patch_channel(cid,{"urgent_enabled":not c["urgent_enabled"]})
            elif action=="interval": state(uid,f"interval:{cid}"); msg(chat,"Envoie l’intervalle en minutes (30 à 1440 ; 90 = 1h30)."); return
            elif action=="limit": state(uid,f"limit:{cid}"); msg(chat,"Envoie la limite quotidienne (1 à 30)."); return
            elif action=="delete": db("DELETE","channels",{"id":f"eq.{cid}"})
            menu(uid,chat)
        except Exception: log.exception("callback action")

def poll_updates():
    rows=db("GET","bot_state",{"telegram_id":"eq.0","select":"state","limit":"1"})
    offset=int(rows[0]["state"]) if rows else 0
    try:
        updates=tg("getUpdates",{"offset":offset,"timeout":0,"allowed_updates":["message","callback_query"]})
    except requests.exceptions.RequestException as e:
        log.warning("Could not poll Telegram updates this cycle; will try again next run: %s", e)
        return
    for u in updates[:100]:
        try:
            if "message" in u:on_message(u["message"])
            elif "callback_query" in u:on_callback(u["callback_query"])
        except Exception:log.exception("update handling")
        offset=u["update_id"]+1
        state(0,str(offset))

def ai_rewrite(title, summary, lang):
    if not AI_KEY:return summary
    instruction="Résume en français en deux phrases maximum, sans inventer." if lang=="fr" else "Summarize in English in at most two sentences. Do not invent."
    try:
        r=requests.post(AI_URL+"/chat/completions",headers={"Authorization":"Bearer "+AI_KEY},
          json={"model":AI_MODEL,"messages":[{"role":"system","content":instruction},{"role":"user","content":title+"\n"+summary}],"temperature":0.3},timeout=20)
        r.raise_for_status(); return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as e:log.warning("AI fallback: %s",e); return summary

def get_articles():
    out=[]
    for url in FEEDS:
        try:
            f=feedparser.parse(url)
            for e in f.entries[:20]:
                link=(e.get("link") or "").strip(); title=re.sub(r"\s+"," ",e.get("title") or "").strip()
                if not link or not title:continue
                summary=html.unescape(re.sub(r"<[^>]*>"," ",e.get("summary") or e.get("description") or title))
                summary=re.sub(r"\s+"," ",summary).strip()[:900]
                blob=(title+" "+summary).lower()
                cat=next((c for c in CATS if c in blob),"web3")
                urgent=any(w in blob for w in URGENT)
                pub=e.get("published_parsed") or e.get("updated_parsed")
                try: stamp=time.mktime(pub) if pub else time.time()
                except Exception: stamp=time.time()
                out.append({"url":link,"title":title,"summary":summary,"category":cat,"urgent":urgent,"published":stamp})
        except Exception as e:log.warning("RSS %s: %s",url,e)
    return sorted(out,key=lambda x:(x["urgent"],x["published"]),reverse=True)

def publish():
    rows=db("GET","channels",{"select":"*","paused":"eq.false","order":"id.asc"})
    articles=get_articles()
    now=datetime.now(timezone.utc)
    for c in rows:
        try:
            cid=c["id"]; lang=c.get("language","fr")
            since=(now-timedelta(hours=24)).isoformat()
            sent=db("GET","sent_articles",{"channel_id":f"eq.{cid}","sent_at":f"gte.{since}","select":"id"})
            if len(sent)>=int(c.get("daily_limit",10)):continue
            due=True
            if c.get("last_posted_at"):
                last=datetime.fromisoformat(c["last_posted_at"].replace("Z","+00:00"))
                due=now-last>=timedelta(minutes=int(c.get("interval_minutes",90)))
            for a in articles:
                if a["category"] not in (c.get("categories") or CATS):continue
                if a["urgent"] and not c.get("urgent_enabled",True):continue
                if not a["urgent"] and not due:continue
                duplicate=db("GET","sent_articles",{"channel_id":f"eq.{cid}","article_url":"eq."+a["url"],"select":"id","limit":"1"})
                if duplicate:continue
                summary=ai_rewrite(a["title"],a["summary"],lang)
                label="Lire la source" if lang=="fr" else "Read source"
                text=f"📰 <b>{html.escape(a['title'])}</b>\n\n{html.escape(summary)}\n\n🔎 <a href=\"{html.escape(a['url'],quote=True)}\">{label}</a>\n\n#Web3 #{a['category'].capitalize()}"
                tg("sendMessage",{"chat_id":c["chat_id"],"text":text,"parse_mode":"HTML","disable_web_page_preview":True})
                upsert("sent_articles",{"channel_id":cid,"article_url":a["url"],"title":a["title"]})
                patch_channel(cid,{"last_posted_at":now.isoformat()})
                break
        except Exception:log.exception("publish channel %s",c.get("id"))

def main():
    try:tg("deleteWebhook",{"drop_pending_updates":False})
    except Exception as e:log.warning("webhook check: %s",e)
    end=time.time()+int(os.getenv("POLL_SECONDS","20"))
    while time.time()<end:
        poll_updates(); time.sleep(2)
    publish()

if __name__=="__main__":main()
