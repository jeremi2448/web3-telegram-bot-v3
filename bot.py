import os, re, json, time, sqlite3, hashlib, logging, asyncio
from datetime import datetime, timezone, timedelta
from html import escape
import requests, feedparser
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, ContextTypes, filters

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("web3bot")
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
DB = os.getenv("DB_PATH", "web3bot.db")
AI_KEY = os.getenv("AI_API_KEY", "").strip()
AI_URL = os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "openai/gpt-oss-120b")
INTERVAL = max(5, int(os.getenv("DEFAULT_INTERVAL_MINUTES", "90")))
DAILY_LIMIT = max(1, int(os.getenv("DEFAULT_DAILY_LIMIT", "10")))
POLL_SECONDS = max(60, int(os.getenv("POLL_SECONDS", "300")))
FEEDS = ["https://www.coindesk.com/arc/outboundfeeds/rss/", "https://cointelegraph.com/rss",
 "https://decrypt.co/feed", "https://www.theblock.co/rss.xml", "https://bitcoinmagazine.com/.rss/full/",
 "https://blockworks.co/feed", "https://cryptoslate.com/feed/"]
CATS = {"bitcoin":["bitcoin","btc"],"ethereum":["ethereum"," ether"," eth "],"defi":["defi","uniswap","aave"],
 "ai":["artificial intelligence","machine learning"," ai "],"regulation":["regulation"," sec ","regulator","lawsuit"],
 "security":["hack","exploit","vulnerability","stolen"],"markets":["market","price","trading","etf"],
 "web3":["web3","blockchain"," nft","layer 2","layer-2"]}
URGENT = ["hack","exploit","hacked","security breach","stolen","critical vulnerability"]

def db():
 c=sqlite3.connect(DB,timeout=30); c.row_factory=sqlite3.Row
 c.execute("PRAGMA journal_mode=WAL")
 c.execute("CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY,lang TEXT,created TEXT)")
 c.execute("""CREATE TABLE IF NOT EXISTS channels(id INTEGER PRIMARY KEY AUTOINCREMENT,owner INTEGER,chat_id TEXT,title TEXT,
 lang TEXT,interval INTEGER,daily_limit INTEGER,categories TEXT,urgent INTEGER DEFAULT 1,active INTEGER DEFAULT 1,last_normal TEXT,
 created TEXT,UNIQUE(owner,chat_id))""")
 c.execute("CREATE TABLE IF NOT EXISTS sent(channel_id INTEGER,article_id TEXT,sent_at TEXT,PRIMARY KEY(channel_id,article_id))")
 c.execute("CREATE TABLE IF NOT EXISTS pending(user_id INTEGER PRIMARY KEY,action TEXT)")
 c.commit(); return c

def lang_for(uid):
 c=db(); r=c.execute("SELECT lang FROM users WHERE user_id=?",(uid,)).fetchone()
 if not r: c.execute("INSERT OR IGNORE INTO users VALUES(?,?,?)",(uid,"fr",datetime.now(timezone.utc).isoformat())); c.commit(); v="fr"
 else: v=r["lang"] or "fr"
 c.close(); return v

def t(l,fr,en): return fr if l=="fr" else en
def menu(l):
 return InlineKeyboardMarkup([
 [InlineKeyboardButton(t(l,"➕ Ajouter un canal","➕ Add a channel"),callback_data="add")],
 [InlineKeyboardButton(t(l,"📡 Mes canaux","📡 My channels"),callback_data="channels"),
  InlineKeyboardButton(t(l,"⚙️ Paramètres","⚙️ Settings"),callback_data="settings")],
 [InlineKeyboardButton(t(l,"📊 Statistiques","📊 Statistics"),callback_data="stats"),
  InlineKeyboardButton(t(l,"🔔 Alertes","🔔 Alerts"),callback_data="alerts")],
 [InlineKeyboardButton(t(l,"⏸ Pause / Reprendre","⏸ Pause / Resume"),callback_data="pause"),
  InlineKeyboardButton(t(l,"🌐 Langue","🌐 Language"),callback_data="language")]])

async def start(u,ctx):
 l=lang_for(u.effective_user.id)
 await u.message.reply_text(t(l,"Bienvenue sur Web3 News Bot ! Choisis une option.","Welcome to Web3 News Bot! Choose an option."),reply_markup=menu(l))

async def help_cmd(u,ctx):
 l=lang_for(u.effective_user.id)
 await u.message.reply_text(t(l,"Utilise /start pour ouvrir le menu. Pour ajouter un canal, ajoute le bot comme administrateur puis envoie @nom_du_canal ou son identifiant.","Use /start to open the menu. Add the bot as channel admin, then send @channelname or its numeric ID."))

async def cb(u,ctx):
 q=u.callback_query; await q.answer(); uid=q.from_user.id; l=lang_for(uid); d=q.data
 if d=="language":
  await q.edit_message_text(t(l,"Choisis ta langue :","Choose your language:"),reply_markup=InlineKeyboardMarkup([
   [InlineKeyboardButton("🇫🇷 Français",callback_data="lang_fr"),InlineKeyboardButton("🇬🇧 English",callback_data="lang_en")],
   [InlineKeyboardButton("⬅️ Menu",callback_data="home")]]))
 elif d.startswith("lang_"):
  nl=d[-2:]; c=db(); c.execute("UPDATE users SET lang=? WHERE user_id=?",(nl,uid)); c.commit(); c.close()
  await q.edit_message_text(t(nl,"Langue mise à jour.","Language updated."),reply_markup=menu(nl))
 elif d=="home": await q.edit_message_text(t(l,"Menu principal","Main menu"),reply_markup=menu(l))
 elif d=="add":
  c=db(); c.execute("INSERT OR REPLACE INTO pending VALUES(?,?)",(uid,"add")); c.commit(); c.close()
  await q.edit_message_text(t(l,"1. Ajoute le bot comme administrateur du canal avec le droit de publier.\n2. Envoie @nom_du_canal ou l'identifiant numérique ici.\nLe bot vérifiera ses droits.","1. Add the bot as channel admin with permission to post.\n2. Send @channelname or its numeric ID here.\nThe bot will verify its permissions."),
   reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Menu",callback_data="home")]]))
 elif d=="channels":
  c=db(); rows=c.execute("SELECT id,title,active,lang FROM channels WHERE owner=?",(uid,)).fetchall(); c.close()
  kb=[]
  msg=t(l,"Tes canaux :","Your channels:")
  for r in rows:
   msg+=f"\n• {escape(r['title'])} — {'🟢' if r['active'] else '⏸'} — {r['lang'].upper()}"
   kb.append([InlineKeyboardButton("⚙️ "+r["title"][:30],callback_data=f"ch_{r['id']}")])
  if not rows: msg=t(l,"Aucun canal enregistré.","No channels registered.")
  kb += [[InlineKeyboardButton("➕ Ajouter",callback_data="add")],[InlineKeyboardButton("⬅️ Menu",callback_data="home")]]
  await q.edit_message_text(msg,reply_markup=InlineKeyboardMarkup(kb),parse_mode="HTML")
 elif d.startswith("ch_"):
  cid=int(d.split("_")[1]); c=db(); r=c.execute("SELECT * FROM channels WHERE id=? AND owner=?",(cid,uid)).fetchone(); c.close()
  if not r: await q.edit_message_text("Canal introuvable.",reply_markup=menu(l)); return
  await q.edit_message_text(f"{escape(r['title'])}\n{r['interval']} min • {r['daily_limit']} posts/day • {r['lang'].upper()}",
   reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("⏸ / ▶️ Pause",callback_data=f"toggle_{cid}")],
   [InlineKeyboardButton("🔔 Alertes",callback_data=f"alert_{cid}")],[InlineKeyboardButton("🗑 Supprimer",callback_data=f"del_{cid}")],
   [InlineKeyboardButton("⬅️ Mes canaux",callback_data="channels")]]),parse_mode="HTML")
 elif d.startswith("toggle_"):
  cid=int(d.split("_")[1]); c=db(); r=c.execute("SELECT active FROM channels WHERE id=? AND owner=?",(cid,uid)).fetchone()
  if r: c.execute("UPDATE channels SET active=? WHERE id=?",(0 if r["active"] else 1,cid))
  c.commit(); c.close(); await q.edit_message_text(t(l,"État mis à jour.","Status updated."),reply_markup=menu(l))
 elif d.startswith("alert_"):
  cid=int(d.split("_")[1]); c=db(); r=c.execute("SELECT urgent FROM channels WHERE id=? AND owner=?",(cid,uid)).fetchone()
  if r: c.execute("UPDATE channels SET urgent=? WHERE id=?",(0 if r["urgent"] else 1,cid))
  c.commit(); c.close(); await q.edit_message_text(t(l,"Préférence d'alerte mise à jour.","Alert setting updated."),reply_markup=menu(l))
 elif d.startswith("del_"):
  cid=int(d.split("_")[1]); c=db(); c.execute("DELETE FROM sent WHERE channel_id=?",(cid,)); c.execute("DELETE FROM channels WHERE id=? AND owner=?",(cid,uid)); c.commit(); c.close()
  await q.edit_message_text(t(l,"Canal supprimé.","Channel removed."),reply_markup=menu(l))
 elif d=="settings":
  await q.edit_message_text(t(l,f"Valeurs par défaut : {INTERVAL} minutes, {DAILY_LIMIT} publications par jour et par canal. La langue est réglée lors de l'ajout du canal.",
   f"Defaults: {INTERVAL} minutes, {DAILY_LIMIT} posts per day per channel. Channel language is set when the channel is added."),reply_markup=menu(l))
 elif d=="stats":
  c=db(); n=c.execute("SELECT COUNT(*) n FROM channels WHERE owner=?",(uid,)).fetchone()["n"]
  p=c.execute("SELECT COUNT(*) n FROM sent s JOIN channels ch ON ch.id=s.channel_id WHERE ch.owner=? AND date(s.sent_at)=date('now')",(uid,)).fetchone()["n"]; c.close()
  await q.edit_message_text(t(l,f"Canaux : {n}\nPublications aujourd'hui : {p}",f"Channels: {n}\nPosts today: {p}"),reply_markup=menu(l))
 elif d=="alerts":
  await q.edit_message_text(t(l,"Dans « Mes canaux », ouvre un canal puis utilise le bouton Alertes.","Open a channel under My channels and use its Alerts button."),reply_markup=menu(l))
 elif d=="pause":
  c=db(); rows=c.execute("SELECT active FROM channels WHERE owner=?",(uid,)).fetchall()
  new=0 if any(x["active"] for x in rows) else 1
  c.execute("UPDATE channels SET active=? WHERE owner=?",(new,uid)); c.commit(); c.close()
  await q.edit_message_text(t(l,"État de tes canaux mis à jour.","Your channels' status has been updated."),reply_markup=menu(l))

async def text_in(u,ctx):
 uid=u.effective_user.id; l=lang_for(uid); val=u.message.text.strip(); c=db()
 p=c.execute("SELECT action FROM pending WHERE user_id=?",(uid,)).fetchone()
 if not p: c.close(); await u.message.reply_text(t(l,"Utilise /start pour ouvrir le menu.","Use /start to open the menu."),reply_markup=menu(l)); return
 try:
  chat=await ctx.bot.get_chat(val); me=await ctx.bot.get_me(); member=await ctx.bot.get_chat_member(chat.id,me.id)
  if str(member.status) not in ("administrator","creator"): raise ValueError("Le bot doit être administrateur.")
  if str(member.status)=="administrator" and getattr(member,"can_post_messages",True) is False: raise ValueError("Permission de publication manquante.")
  title=chat.title or chat.username or str(chat.id)
  c.execute("INSERT INTO channels(owner,chat_id,title,lang,interval,daily_limit,categories,urgent,active,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
   (uid,str(chat.id),title,l,INTERVAL,DAILY_LIMIT,json.dumps(list(CATS)),1,1,datetime.now(timezone.utc).isoformat()))
  c.execute("DELETE FROM pending WHERE user_id=?",(uid,)); c.commit(); c.close()
  await u.message.reply_text(t(l,f"✅ Canal « {title} » ajouté. Le bot est prêt à publier.",f"✅ Channel “{title}” added. The bot is ready to publish."),reply_markup=menu(l))
 except Exception as e:
  c.close(); await u.message.reply_text(t(l,f"Ajout impossible : {e}. Vérifie les droits du bot et réessaie.",f"Could not add channel: {e}. Check the bot's permissions and try again."))

def articles():
 out={}
 for url in FEEDS:
  try:
   f=feedparser.parse(url)
   for e in f.entries[:25]:
    link=e.get("link",""); title=e.get("title","").strip()
    if not link or not title: continue
    summary=e.get("summary","") or e.get("description",""); s=(title+" "+summary).lower()
    cats=[k for k,ws in CATS.items() if any(w in s for w in ws)]
    if not cats: continue
    aid=hashlib.sha256(link.encode()).hexdigest()
    out[aid]={"id":aid,"title":title,"summary":summary,"link":link,"cats":cats,"urgent":any(w in s for w in URGENT)}
  except Exception as e: log.warning("RSS %s: %s",url,e)
 return list(out.values())

def summary(a,l):
 if AI_KEY:
  prompt=f"Write a factual 2-4 sentence crypto news summary in {'French' if l=='fr' else 'English'}. Do not invent facts.\nTitle: {a['title']}\nSource: {a['summary']}"
  try:
   r=requests.post(AI_URL+"/chat/completions",headers={"Authorization":"Bearer "+AI_KEY},
    json={"model":AI_MODEL,"messages":[{"role":"user","content":prompt}],"temperature":0.2},timeout=30)
   r.raise_for_status(); return r.json()["choices"][0]["message"]["content"].strip()
  except Exception as e: log.warning("AI unavailable, fallback: %s",e)
 raw=re.sub(r"<[^>]+>"," ",a["summary"]); raw=re.sub(r"\s+"," ",raw).strip()
 return raw[:600] or ("Nouvelle actualité crypto." if l=="fr" else "New crypto news.")

def publish_cycle():
 items=articles()
 if not items: return
 now=datetime.now(timezone.utc); c=db()
 try:
  for ch in c.execute("SELECT * FROM channels WHERE active=1").fetchall():
   count=c.execute("SELECT COUNT(*) n FROM sent WHERE channel_id=? AND date(sent_at)=date('now')",(ch["id"],)).fetchone()["n"]
   if count>=ch["daily_limit"]: continue
   cats=set(json.loads(ch["categories"])); last=datetime.fromisoformat(ch["last_normal"]) if ch["last_normal"] else None
   due=last is None or now-last>=timedelta(minutes=ch["interval"])
   choices=[]
   for a in items:
    if not cats.intersection(a["cats"]): continue
    if c.execute("SELECT 1 FROM sent WHERE channel_id=? AND article_id=?",(ch["id"],a["id"])).fetchone(): continue
    urgent=bool(a["urgent"] and ch["urgent"])
    if urgent or due: choices.append((a,urgent))
   if not choices: continue
   choices.sort(key=lambda x:x[1],reverse=True); a,urgent=choices[0]
   label="Lire la suite" if ch["lang"]=="fr" else "Read more"
   msg=f"{'🚨' if urgent else '📰'} <b>{escape(a['title'])}</b>\n\n{escape(summary(a,ch['lang']))}\n\n🔗 <a href=\"{escape(a['link'],quote=True)}\">{label}</a>"
   try:
    r=requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",json={"chat_id":ch["chat_id"],"text":msg,"parse_mode":"HTML"},timeout=25); r.raise_for_status()
    c.execute("INSERT OR IGNORE INTO sent VALUES(?,?,?)",(ch["id"],a["id"],now.isoformat()))
    if not urgent: c.execute("UPDATE channels SET last_normal=? WHERE id=?",(now.isoformat(),ch["id"]))
    c.commit()
   except Exception: log.exception("Telegram publish failed for channel %s",ch["id"])
 finally: c.close()

async def scheduler(app):
 while True:
  try: await asyncio.to_thread(publish_cycle)
  except Exception: log.exception("Scheduler error")
  await asyncio.sleep(POLL_SECONDS)

async def post_init(app): app.create_task(scheduler(app))
def main():
 if not TOKEN: raise SystemExit("Set TELEGRAM_BOT_TOKEN in environment variables.")
 db().close()
 app=Application.builder().token(TOKEN).post_init(post_init).build()
 app.add_handler(CommandHandler("start",start)); app.add_handler(CommandHandler("help",help_cmd))
 app.add_handler(CallbackQueryHandler(cb)); app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text_in))
 log.info("Web3 News Bot v3.0 started"); app.run_polling()
if __name__=="__main__": main()
