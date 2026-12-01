import os, re, json, time, logging, sqlite3, asyncio
from datetime import datetime, timezone
from telegram import Update, ChatPermissions, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatMemberStatus
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ChatMemberHandler, ContextTypes, filters

BOT_TOKEN = os.getenv('BOT_TOKEN', '').strip()
OWNER_ID = int(os.getenv('OWNER_ID', '7188212237'))
DB_PATH = os.getenv('DB_PATH', 'moderator.sqlite3')
DELETE_LINKS = os.getenv('DELETE_LINKS', 'true').lower() == 'true'
DELETE_ADS = os.getenv('DELETE_ADS', 'true').lower() == 'true'
BLOCK_NEW_BOTS = os.getenv('BLOCK_NEW_BOTS', 'true').lower() == 'true'
NSFW_ENABLED = os.getenv('NSFW_ENABLED', 'true').lower() == 'true'
NSFW_THRESHOLD = float(os.getenv('NSFW_THRESHOLD', '0.78'))
WARN_LIMIT = int(os.getenv('WARN_LIMIT', '3'))
MUTE_MINUTES = int(os.getenv('MUTE_MINUTES', '60'))
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO').upper()

logging.basicConfig(level=LOG_LEVEL, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('shiraz-moderator')
URL_RE = re.compile(r'(https?://|www\.|t\.me/|telegram\.me/|telegram\.dog/)', re.I)
AD_RE = re.compile(r'(تبلیغ|تبليغ|عضویت رایگان|عضويت رايگان|فروش ویژه|فروش ويژه|تخفیف ویژه|کسب درآمد|درآمد میلیونی|عضوگیری|جذب ممبر|لینک گروه|پیوی بده|دایرکت بده|promo|discount|join us|subscribe)', re.I)


def db():
    con = sqlite3.connect(DB_PATH)
    con.execute('CREATE TABLE IF NOT EXISTS warnings(chat_id INTEGER, user_id INTEGER, count INTEGER DEFAULT 0, PRIMARY KEY(chat_id,user_id))')
    con.execute('CREATE TABLE IF NOT EXISTS settings(chat_id INTEGER, key TEXT, value TEXT, PRIMARY KEY(chat_id,key))')
    con.execute('CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, user_id INTEGER, action TEXT, detail TEXT, created_at TEXT)')
    con.commit()
    return con


def log_action(chat_id, user_id, action, detail=''):
    with db() as con:
        con.execute('INSERT INTO logs(chat_id,user_id,action,detail,created_at) VALUES(?,?,?,?,?)', (chat_id,user_id,action,detail,datetime.now(timezone.utc).isoformat()))


def is_owner(uid): return uid == OWNER_ID

async def is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, uid=None):
    chat = update.effective_chat
    user = update.effective_user
    target = uid if uid is not None else (user.id if user else 0)
    if is_owner(target): return True
    if chat.type == 'private': return is_owner(target)
    try:
        member = await context.bot.get_chat_member(chat.id, target)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except Exception:
        return False

async def admin_only(update, context):
    if not await is_admin(update, context):
        if update.effective_message: await update.effective_message.reply_text('⛔ این دستور فقط برای مدیران است.')
        return False
    return True

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = ('سلام! من ربات مدیریت و امنیت چت روم شیراز هستم.\n\n'
            'برای پنل فارسی در گروه بنویس: پنل\n'
            'دستورات: /help و /id')
    await update.effective_message.reply_text(text)

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        '📚 راهنمای ربات\n'
        'پنل — نمایش پنل مدیریت\n'
        '/id — نمایش شناسه‌ها\n'
        '/warn — اخطار به کاربر با ریپلای\n'
        '/mute 10 — سکوت کاربر با ریپلای (دقیقه)\n'
        '/unmute — رفع سکوت با ریپلای\n'
        '/ban — مسدودکردن کاربر با ریپلای\n'
        '/unban شناسه — رفع مسدودی\n'
        '/stats — گزارش کوتاه\n'
        'تنظیمات ضدلینک و ضدتبلیغ از پنل انجام می‌شود.'
    )

async def id_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    u, c = update.effective_user, update.effective_chat
    await update.effective_message.reply_text(f'شناسه کاربر: {u.id}\nشناسه گروه: {c.id}')

async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type == 'private' and not is_owner(update.effective_user.id):
        return await update.effective_message.reply_text('پنل فقط در گروه و برای مدیران فعال است.')
    if not await admin_only(update, context): return
    chat_id = update.effective_chat.id
    with db() as con:
        vals = dict(con.execute('SELECT key,value FROM settings WHERE chat_id=?', (chat_id,)).fetchall())
    links = vals.get('links', str(DELETE_LINKS)).lower() == 'true'
    ads = vals.get('ads', str(DELETE_ADS)).lower() == 'true'
    nsfw = vals.get('nsfw', str(NSFW_ENABLED)).lower() == 'true'
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton(f'لینک‌ها: {"روشن ✅" if links else "خاموش ❌"}', callback_data='toggle:links')],
        [InlineKeyboardButton(f'تبلیغات: {"روشن ✅" if ads else "خاموش ❌"}', callback_data='toggle:ads')],
        [InlineKeyboardButton(f'بررسی عکس نامناسب: {"روشن ✅" if nsfw else "خاموش ❌"}', callback_data='toggle:nsfw')],
        [InlineKeyboardButton('📊 گزارش گروه', callback_data='stats')]
    ])
    await update.effective_message.reply_text('🛡 پنل مدیریت چت روم شیراز', reply_markup=kb)

async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not await is_admin(update, context, q.from_user.id):
        return await q.answer('فقط مدیران اجازه دارند.', show_alert=True)
    await q.answer()
    chat_id = q.message.chat_id
    if q.data == 'stats':
        with db() as con:
            count = con.execute('SELECT COUNT(*) FROM logs WHERE chat_id=?', (chat_id,)).fetchone()[0]
        return await q.edit_message_text(f'📊 تعداد اقدامات ثبت‌شده: {count}')
    _, key = q.data.split(':', 1)
    with db() as con:
        row = con.execute('SELECT value FROM settings WHERE chat_id=? AND key=?', (chat_id,key)).fetchone()
        current = row[0].lower() == 'true' if row else {'links':DELETE_LINKS,'ads':DELETE_ADS,'nsfw':NSFW_ENABLED}[key]
        new = 'false' if current else 'true'
        con.execute('INSERT OR REPLACE INTO settings(chat_id,key,value) VALUES(?,?,?)', (chat_id,key,new))
    await panel(update, context)

async def warn_user(update, context, target_id, reason='قوانین گروه'):
    chat_id = update.effective_chat.id
    with db() as con:
        row = con.execute('SELECT count FROM warnings WHERE chat_id=? AND user_id=?', (chat_id,target_id)).fetchone()
        count = (row[0] if row else 0) + 1
        con.execute('INSERT OR REPLACE INTO warnings(chat_id,user_id,count) VALUES(?,?,?)', (chat_id,target_id,count))
    log_action(chat_id,target_id,'warn',reason)
    if count >= WARN_LIMIT:
        try:
            until = int(time.time()) + MUTE_MINUTES*60
            await context.bot.restrict_chat_member(chat_id,target_id, ChatPermissions(can_send_messages=False), until_date=until)
            log_action(chat_id,target_id,'auto_mute',f'{MUTE_MINUTES} min')
            await context.bot.send_message(chat_id=chat_id, text=f'⚠️ کاربر {target_id} به {count} اخطار رسید و {MUTE_MINUTES} دقیقه سکوت شد.')
        except Exception as e:
            await update.effective_message.reply_text(f'اخطار ثبت شد ({count})؛ محدودسازی انجام نشد: {e}')
    else:
        await context.bot.send_message(chat_id=chat_id, text=f'⚠️ اخطار {count} از {WARN_LIMIT} برای کاربر {target_id}.')

async def replied_target(update):
    m = update.effective_message
    if m and m.reply_to_message:
        return m.reply_to_message.from_user.id
    return None

async def warn_cmd(update, context):
    if not await admin_only(update,context): return
    target = await replied_target(update)
    if not target: return await update.effective_message.reply_text('روی پیام کاربر ریپلای کن و /warn بزن.')
    await warn_user(update,context,target,'اخطار مدیر')

async def mute_cmd(update, context):
    if not await admin_only(update,context): return
    target = await replied_target(update)
    if not target: return await update.effective_message.reply_text('روی پیام کاربر ریپلای کن و /mute 10 بزن.')
    try: mins = max(1,min(10080,int(context.args[0]))) if context.args else 60
    except ValueError: mins = 60
    await context.bot.restrict_chat_member(update.effective_chat.id,target,ChatPermissions(can_send_messages=False),until_date=int(time.time())+mins*60)
    log_action(update.effective_chat.id,target,'mute',f'{mins} min')
    await update.effective_message.reply_text(f'🔇 کاربر به مدت {mins} دقیقه سکوت شد.')

async def unmute_cmd(update, context):
    if not await admin_only(update,context): return
    target = await replied_target(update)
    if not target: return await update.effective_message.reply_text('روی پیام کاربر ریپلای کن و /unmute بزن.')
    await context.bot.restrict_chat_member(update.effective_chat.id,target,ChatPermissions(can_send_messages=True,can_send_audios=True,can_send_documents=True,can_send_photos=True,can_send_videos=True,can_send_video_notes=True,can_send_voice_notes=True,can_send_polls=True,can_send_other_messages=True,can_add_web_page_previews=True))
    log_action(update.effective_chat.id,target,'unmute')
    await update.effective_message.reply_text('🔊 سکوت کاربر برداشته شد.')

async def ban_cmd(update, context):
    if not await admin_only(update,context): return
    target = await replied_target(update)
    if not target: return await update.effective_message.reply_text('روی پیام کاربر ریپلای کن و /ban بزن.')
    await context.bot.ban_chat_member(update.effective_chat.id,target)
    log_action(update.effective_chat.id,target,'ban')
    await update.effective_message.reply_text('⛔ کاربر مسدود شد.')

async def unban_cmd(update, context):
    if not await admin_only(update,context): return
    if not context.args: return await update.effective_message.reply_text('/unban شناسه_کاربر')
    try: target=int(context.args[0])
    except ValueError: return await update.effective_message.reply_text('شناسه نامعتبر است.')
    await context.bot.unban_chat_member(update.effective_chat.id,target,only_if_banned=True)
    log_action(update.effective_chat.id,target,'unban')
    await update.effective_message.reply_text('✅ مسدودی برداشته شد.')

async def stats_cmd(update, context):
    if not await admin_only(update,context): return
    with db() as con:
        rows = con.execute('SELECT action,COUNT(*) FROM logs WHERE chat_id=? GROUP BY action ORDER BY COUNT(*) DESC', (update.effective_chat.id,)).fetchall()
    body='\n'.join(f'• {a}: {n}' for a,n in rows) or 'هنوز گزارشی ثبت نشده.'
    await update.effective_message.reply_text('📊 گزارش اقدامات\n'+body)

async def setting(chat_id, key, default):
    with db() as con:
        row=con.execute('SELECT value FROM settings WHERE chat_id=? AND key=?',(chat_id,key)).fetchone()
    return row[0].lower()=='true' if row else default

_NUDE_DETECTOR = None

async def check_image(path):
    """Optional NudeNet classifier. If unavailable, return None (never auto-delete on uncertainty)."""
    global _NUDE_DETECTOR
    try:
        if _NUDE_DETECTOR is None:
            from nudenet import NudeDetector
            _NUDE_DETECTOR = await asyncio.to_thread(NudeDetector)
        results = await asyncio.to_thread(_NUDE_DETECTOR.detect, path)
        risky = {'FEMALE_GENITALIA_EXPOSED','MALE_GENITALIA_EXPOSED','FEMALE_BREAST_EXPOSED','ANUS_EXPOSED','BUTTOCKS_EXPOSED'}
        score = max([float(x.get('score',0)) for x in results if x.get('class') in risky] or [0.0])
        return score
    except Exception as e:
        log.warning('NSFW classifier unavailable: %s',e)
        return None

async def moderate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    m=update.effective_message
    if not m or not update.effective_chat or update.effective_chat.type=='private' or not m.from_user: return
    if await is_admin(update,context,m.from_user.id): return
    chat_id=m.chat_id; uid=m.from_user.id
    text=' '.join(filter(None,[m.text,m.caption]))
    if DELETE_LINKS and await setting(chat_id,'links',DELETE_LINKS) and URL_RE.search(text):
        try:
            await m.delete(); log_action(chat_id,uid,'delete_link',text[:120])
            await warn_user(update,context,uid,'ارسال لینک')
        except Exception as e: log.warning('delete link failed: %s',e)
        return
    if DELETE_ADS and await setting(chat_id,'ads',DELETE_ADS) and AD_RE.search(text):
        try:
            await m.delete(); log_action(chat_id,uid,'delete_ad',text[:120])
            await warn_user(update,context,uid,'تبلیغات')
        except Exception as e: log.warning('delete ad failed: %s',e)
        return
    if NSFW_ENABLED and await setting(chat_id,'nsfw',NSFW_ENABLED) and m.photo:
        photo=m.photo[-1]
        try:
            f=await context.bot.get_file(photo.file_id)
            path=f'/tmp/nsfw_{chat_id}_{m.message_id}.jpg'
            await f.download_to_drive(path)
            score=await check_image(path)
            try: os.remove(path)
            except OSError: pass
            if score is not None and score >= NSFW_THRESHOLD:
                await m.delete(); log_action(chat_id,uid,'delete_nsfw',f'{score:.2f}')
                await warn_user(update,context,uid,'ارسال تصویر نامناسب')
        except Exception as e: log.warning('image moderation failed: %s',e)

async def new_members(update: Update, context: ContextTypes.DEFAULT_TYPE):
    m=update.effective_message
    if not m or not m.new_chat_members: return
    for member in m.new_chat_members:
        if member.is_bot and BLOCK_NEW_BOTS and member.id != context.bot.id:
            try:
                await context.bot.ban_chat_member(m.chat_id,member.id)
                log_action(m.chat_id,member.id,'block_bot','ورود ربات جدید')
                await m.reply_text('⛔ ورود ربات جدید مجاز نیست؛ ربات حذف شد.')
            except Exception as e: log.warning('could not block bot %s: %s',member.id,e)
        elif not member.is_bot:
            await m.reply_text(f'سلام {member.mention_html()}، به چت روم شیراز خوش اومدی 🌹', parse_mode='HTML')

async def chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cm=update.chat_member
    if not cm: return
    new=cm.new_chat_member
    if new.user.is_bot and new.user.id != context.bot.id and new.status in ('member','administrator') and BLOCK_NEW_BOTS:
        try:
            await context.bot.ban_chat_member(update.effective_chat.id,new.user.id)
            log_action(update.effective_chat.id,new.user.id,'block_bot','افزوده‌شدن ربات')
        except Exception as e: log.warning('chat member bot block failed: %s',e)

async def text_panel(update, context):
    t=(update.effective_message.text or '').strip().lower()
    if t in ('پنل','منو','مدیریت','پنل مدیریت'):
        await panel(update,context)

async def error_handler(update, context):
    log.exception('Update error',exc_info=context.error)

async def post_init(app):
    await app.bot.set_my_commands([])
    log.info('Shiraz Moderator started')


def main():
    if not BOT_TOKEN:
        raise SystemExit('BOT_TOKEN is missing. Set it in Railway Variables.')
    app=Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler('start',start))
    app.add_handler(CommandHandler('help',help_cmd))
    app.add_handler(CommandHandler('id',id_cmd))
    app.add_handler(CommandHandler('warn',warn_cmd))
    app.add_handler(CommandHandler('mute',mute_cmd))
    app.add_handler(CommandHandler('unmute',unmute_cmd))
    app.add_handler(CommandHandler('ban',ban_cmd))
    app.add_handler(CommandHandler('unban',unban_cmd))
    app.add_handler(CommandHandler('stats',stats_cmd))
    app.add_handler(CallbackQueryHandler(panel_callback,pattern=r'^(toggle:|stats$)'))
    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS,new_members))
    app.add_handler(ChatMemberHandler(chat_member_update,ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO | filters.CAPTION) & ~filters.COMMAND,moderate),group=0)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text_panel),group=1)
    app.add_error_handler(error_handler)
    app.run_polling(allowed_updates=Update.ALL_TYPES,drop_pending_updates=True)

if __name__=='__main__': main()
