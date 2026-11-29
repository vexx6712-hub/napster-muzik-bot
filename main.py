import os
import sys
import time
import threading
import logging
from typing import Dict, Optional

import telebot
from telebot import types

# Add local path so modules resolve seamlessly
sys.path.insert(0, os.path.dirname(__file__))

from napster_modules import ProxyManager, MusicDownloader, QueueManager, CleanerService

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("napster_bot")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def _load_dotenv_if_present(env_path: str):
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ and v:
                    os.environ[k] = v
    except Exception:
        pass

_load_dotenv_if_present(os.path.join(BASE_DIR, ".env"))

LOCAL_RUN_DIR = os.path.join(BASE_DIR, "local_run")
_USE_LOCAL_RUN = (os.name == "nt" or os.path.isdir(LOCAL_RUN_DIR))

TOKEN = os.getenv("BOT_TOKEN", "").strip()
_DEFAULT_DOWNLOAD_DIR = os.path.join(LOCAL_RUN_DIR, "napster", "downloads") if _USE_LOCAL_RUN else "/root/berlinmuzik/downloads"
_DEFAULT_CACHE_DIR = os.path.join(LOCAL_RUN_DIR, "napster", "cache") if _USE_LOCAL_RUN else "/root/berlinmuzik/cache"
DOWNLOAD_DIR = os.path.abspath(os.getenv("DOWNLOAD_DIR") or _DEFAULT_DOWNLOAD_DIR)
CACHE_DIR = os.path.abspath(os.getenv("CACHE_DIR") or _DEFAULT_CACHE_DIR)
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

# Initialize core services
proxy_manager = ProxyManager()
downloader = MusicDownloader(DOWNLOAD_DIR, CACHE_DIR, proxy_manager=proxy_manager)
queue_manager = QueueManager()
cleaner = CleanerService(DOWNLOAD_DIR, CACHE_DIR, max_age_seconds=7200)

bot = telebot.TeleBot(TOKEN if TOKEN else "123456:PLACEHOLDER", parse_mode="HTML")

# In-memory search sessions store: session_id -> list of search results
_search_sessions: Dict[str, list] = {}
_session_lock = threading.Lock()

def format_duration(seconds: int) -> str:
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"

def is_owner(user_id: int) -> bool:
    return OWNER_ID != 0 and user_id == OWNER_ID

def start_cleaner_thread():
    """Runs cleanup periodically in the background"""
    def loop():
        while True:
            time.sleep(1800) # Every 30 mins
            try:
                removed = cleaner.run_cleaning()
                if removed:
                    logger.info(f"Cleaner thread deleted {removed} old cache/download files.")
            except Exception as e:
                logger.error(f"Cleaner loop error: {e}")
    t = threading.Thread(target=loop, daemon=True)
    t.start()

start_cleaner_thread()

# ----------------- COMMAND HANDLERS -----------------

@bot.message_handler(commands=['start'])
def cmd_start(msg):
    first_name = msg.from_user.first_name or "Müziksever"
    markup = types.InlineKeyboardMarkup(row_width=2)
    b1 = types.InlineKeyboardButton("🎵 Şarkı Ara", switch_inline_query_current_chat="/ara ")
    b2 = types.InlineKeyboardButton("📋 Kuyruğum", callback_data="btn_queue")
    b3 = types.InlineKeyboardButton("ℹ️ Yardım", callback_data="btn_help")
    b4 = types.InlineKeyboardButton("👑 Sahip", url="https://t.me/your_support_handle")
    markup.add(b1, b2)
    markup.add(b3, b4)

    text = (
        f"🎧 <b>Hoş geldin, {first_name}!</b>\n\n"
        f"🎶 <b>NAPSTER MÜZİK BOTU — TAM KADRO SÜRÜM</b>\n"
        f"Milyonlarca şarkıyı en yüksek ses kalitesinde (320kbps MP3) dinleyebilir, arayabilir, kuyruğa ekleyebilir ve Telegram üzerinden anında indirebilirsiniz.\n\n"
        f"📌 <b>Öne Çıkan Özellikler:</b>\n"
        f"• <b>İlk 5 Arama Sonucu:</b> Butonlarla dilediğin versiyonu seç\n"
        f"• <b>Kuyruk / Liste Yönetimi:</b> Şarkıları sıraya koy\n"
        f"• <b>Oynatma Kontrolleri:</b> /sonraki, /onceki, /durdur, /devam, /ses\n"
        f"• <b>Kapak & Meta Veri:</b> Orijinal kapak görseli ve sanatçı bilgisi\n"
        f"• <b>Proxy & Yedekleme:</b> Kesintisiz akış ve güvenli yapı\n\n"
        f"✨ <i>Kullanım: /ara [şarkı] veya /play [şarkı]</i>"
    )
    bot.send_message(msg.chat.id, text, reply_markup=markup)

@bot.message_handler(commands=['yardim', 'help'])
def cmd_help(msg):
    text = (
        f"📖 <b>NAPSTER MÜZİK KOMUT KILAVUZU</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🔍 <code>/ara [şarkı adı]</code> - İlk 5 YouTube sonucunu listeler ve seçim sunar\n"
        f"▶️ <code>/play [şarkı / link]</code> - Doğrudan arar ve çalar/gönderir\n"
        f"📥 <code>/indir [şarkı]</code> - Şarkıyı en yüksek kalitede MP3 olarak indirir\n"
        f"📋 <code>/kuyruk</code> veya <code>/queue</code> - Mevcut şarkı kuyruğunu gösterir\n"
        f"⏭ <code>/sonraki</code> veya <code>/gec</code> - Sıradaki şarkıya geçer\n"
        f"⏮ <code>/onceki</code> - Önceki şarkıya döner\n"
        f"⏸ <code>/durdur</code> - Oynatmayı duraklatır\n"
        f"▶️ <code>/devam</code> - Oynatmaya devam eder\n"
        f"🔊 <code>/ses [0-100]</code> - Ses düzeyini ayarlar\n"
        f"⏹ <code>/temizle</code> - Kuyruğu tamamen boşaltır\n"
        f"⚙️ <code>/durum</code> - Proxy ve sistem durumunu gösterir\n"
        f"👑 <code>/panel</code>, <code>/temizlik</code> - Yönetici araçları (Yalnızca Sahip)\n"
        f"🧹 Otomatik Önbellek: 2 saatte bir temizlik çalışır\n\n"
        f"👑 <b>Geliştirici:</b> @your_support_handle"
    )
    bot.send_message(msg.chat.id, text)

@bot.message_handler(commands=['durum', 'status'])
def cmd_status(msg):
    ps = proxy_manager.get_status_summary()
    if ps["configured_count"] == 0:
        proxy_info = "Yapılandırılmamış (Doğrudan Bağlantı)"
    elif ps["active_masked"]:
        lat = f" • {ps['active_latency_ms']}ms" if ps["active_latency_ms"] is not None else ""
        proxy_info = (
            f"<code>{ps['active_masked']}</code> ({ps['healthy_count']}/{ps['configured_count']} sağlıklı, "
            f"mod: {ps['mode']}{lat})"
        )
    else:
        proxy_info = f"⚠️ {ps['configured_count']} proxy tanımlı ama erişilemiyor (Doğrudan yedek)"
    cookies_status = "Aktif" if (downloader.cookies_file and os.path.exists(downloader.cookies_file)) else "Yok"
    cur = queue_manager.get_current(msg.chat.id)
    cur_title = cur['title'] if cur else "Yok"
    text = (
        f"⚙️ <b>NAPSTER MÜZİK SİSTEM DURUMU</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🌐 <b>Proxy Havuzu:</b> {proxy_info}\n"
        f"🍪 <b>YouTube Çerez:</b> {cookies_status}\n"
        f"📁 <b>İndirme Dizini:</b> <code>{DOWNLOAD_DIR}</code>\n"
        f"⚡ <b>Temizlik Hizmeti:</b> Aktif (otomatik döngü)\n"
        f"🎵 <b>Şu An Çalan:</b> {cur_title}\n"
        f"⏸ <b>Duraklatıldı mı:</b> {'Evet' if queue_manager.is_paused(msg.chat.id) else 'Hayır'}\n"
        f"🔊 <b>Ses Seviyesi:</b> %{queue_manager.get_volume(msg.chat.id)}\n"
        f"🎧 <b>Kuyruktaki Parça Sayısı:</b> {len(queue_manager.get_queue(msg.chat.id))}"
    )
    bot.send_message(msg.chat.id, text)

# ----------------- PLAYBACK CONTROL COMMANDS -----------------

@bot.message_handler(commands=['durdur', 'pause'])
def cmd_pause(msg):
    chat_id = msg.chat.id
    if queue_manager.pause(chat_id):
        bot.send_message(chat_id, "⏸ <b>Oynatma duraklatıldı.</b> Devam etmek için /devam yazabilirsiniz.")
    else:
        bot.send_message(chat_id, "ℹ️ Şu anda çalan aktif bir şarkı bulunamadı.")

@bot.message_handler(commands=['devam', 'resume'])
def cmd_resume(msg):
    chat_id = msg.chat.id
    if queue_manager.resume(chat_id):
        cur = queue_manager.get_current(chat_id)
        title = cur['title'] if cur else "Şarkı"
        bot.send_message(chat_id, f"▶️ <b>Oynatmaya devam ediliyor:</b> {title}")
    else:
        bot.send_message(chat_id, "ℹ️ Duraklatılmış aktif bir parça bulunamadı.")

@bot.message_handler(commands=['sonraki', 'gec', 'skip'])
def cmd_next(msg):
    chat_id = msg.chat.id
    next_track = queue_manager.pop_next(chat_id)
    if not next_track:
        bot.send_message(chat_id, "ℹ️ Kuyrukta başka parça kalmadı.")
        return
    bot.send_message(chat_id, f"⏭ <b>Sıradaki Parçaya Geçiliyor:</b> {next_track['title']}")
    execute_track_send(chat_id, next_track)

@bot.message_handler(commands=['onceki', 'prev'])
def cmd_prev(msg):
    chat_id = msg.chat.id
    prev_track = queue_manager.pop_previous(chat_id)
    if not prev_track:
        bot.send_message(chat_id, "ℹ️ Oynatma geçmişinde önceki parça bulunamadı.")
        return
    bot.send_message(chat_id, f"⏮ <b>Önceki Parçaya Dönülüyor:</b> {prev_track['title']}")
    execute_track_send(chat_id, prev_track)

@bot.message_handler(commands=['ses', 'volume'])
def cmd_volume(msg):
    chat_id = msg.chat.id
    args = msg.text.split()
    if len(args) < 2:
        current_vol = queue_manager.get_volume(chat_id)
        bot.reply_to(msg, f"🔊 Mevcut ses seviyesi: <b>%{current_vol}</b>\nDeğiştirmek için: <code>/ses 80</code> (0-100 arası)")
        return
    try:
        val = int(args[1])
        new_vol = queue_manager.set_volume(chat_id, val)
        bot.send_message(chat_id, f"🔊 <b>Ses seviyesi %{new_vol} olarak ayarlandı.</b>")
    except ValueError:
        bot.reply_to(msg, "⚠️ Lütfen 0 ile 100 arasında geçerli bir sayı girin.")

# ----------------- OWNER COMMANDS -----------------

@bot.message_handler(commands=['panel', 'admin'])
def cmd_admin_panel(msg):
    if not is_owner(msg.from_user.id):
        bot.reply_to(msg, "⛔ <b>Bu komut yalnızca bot sahibine özeldir.</b>")
        return

    markup = types.InlineKeyboardMarkup(row_width=2)
    b1 = types.InlineKeyboardButton("🧹 Önbelleği Boşalt", callback_data="owner_clean")
    b2 = types.InlineKeyboardButton("⚙️ Sistem Durumu", callback_data="owner_status")
    b3 = types.InlineKeyboardButton("🔄 Proxy Havuzunu Test Et", callback_data="owner_proxy_test")
    markup.add(b1, b2)
    markup.add(b3)

    text = (
        f"👑 <b>NAPSTER YÖNETİCİ PANELİ</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"Yetkili Sahip ID: <code>{OWNER_ID}</code>\n"
        f"Sunucu Temizlik Scripti: <code>/root/berlin_otomatik_temizlik.sh</code>\n"
        f"Tüm sistem bileşenleri ve ortam değişkenleri kontrol altındadır."
    )
    bot.send_message(msg.chat.id, text, reply_markup=markup)

@bot.message_handler(commands=['temizlik', 'clean'])
def cmd_owner_clean(msg):
    if not is_owner(msg.from_user.id):
        bot.reply_to(msg, "⛔ Yetkisiz işlem.")
        return
    count = cleaner.run_cleaning()
    bot.send_message(msg.chat.id, f"🧹 <b>Temizlik tamamlandı:</b> {count} eski geçici dosya silindi.")

@bot.callback_query_handler(func=lambda call: call.data.startswith("owner_"))
def on_owner_callback(call):
    if not is_owner(call.from_user.id):
        bot.answer_callback_query(call.id, "⛔ Yetkisiz işlem!", show_alert=True)
        return
    if call.data == "owner_clean":
        count = cleaner.run_cleaning()
        bot.answer_callback_query(call.id, f"Temizlendi: {count} dosya")
        bot.send_message(call.message.chat.id, f"🧹 <b>Manuel temizlik çalıştırıldı.</b> {count} dosya kaldırıldı.")
    elif call.data == "owner_status":
        bot.answer_callback_query(call.id)
        cmd_status(call.message)
    elif call.data == "owner_proxy_test":
        bot.answer_callback_query(call.id, "Proxy havuzu test ediliyor...")
        ps = proxy_manager.force_health_check_all()
        if ps["configured_count"] == 0:
            bot.send_message(
                call.message.chat.id,
                "🌐 <b>Proxy Havuzu Boş</b>\n\nDoğrudan bağlantı kullanılıyor. Yetkili proxy eklemek için <code>.env</code> dosyasına <code>NAPSTER_PROXY_URL</code> veya <code>NAPSTER_PROXY_LIST</code> ekleyin."
            )
        else:
            lines = [
                f"🌐 <b>PROXY SAĞLIK RAPORU ({ps['healthy_count']}/{ps['configured_count']} sağlıklı)</b>",
                f"Mod: <code>{ps['mode']}</code> | Failover: {ps['failovers']}\n",
            ]
            for e in ps["entries"][:15]:
                icon = "✅" if e["healthy"] else ("⏳" if e["quarantined_sec"] else "❌")
                lat = f" ({e['latency_ms']}ms)" if e["latency_ms"] is not None else ""
                lines.append(f"{icon} <code>{e['proxy']}</code>{lat}")
            bot.send_message(call.message.chat.id, "\n".join(lines))

# ----------------- SEARCH & QUEUE LOGIC -----------------

@bot.message_handler(commands=['ara', 'search'])
def cmd_search(msg):
    args = msg.text.split(maxsplit=1)
    if len(args) < 2:
        bot.reply_to(msg, "⚠️ Lütfen aramak istediğiniz şarkıyı yazın.\nÖrnek: <code>/ara Mor ve Ötesi Bir Derdim Var</code>")
        return
    query = args[1].strip()
    handle_search_query(msg.chat.id, msg.message_id, query)

@bot.message_handler(commands=['play', 'oynat', 'indir', 'bul'])
def cmd_play(msg):
    args = msg.text.split(maxsplit=1)
    if len(args) < 2:
        bot.reply_to(msg, "⚠️ Lütfen oynatmak istediğiniz şarkının adını yazın.\nÖrnek: <code>/play Duman Helal Olsun</code>")
        return
    query = args[1].strip()
    if query.startswith("http://") or query.startswith("https://"):
        trigger_direct_download(msg.chat.id, query, reply_to=msg.message_id)
    else:
        handle_search_query(msg.chat.id, msg.message_id, query)

@bot.message_handler(commands=['kuyruk', 'queue'])
def cmd_queue(msg):
    show_queue(msg.chat.id)

@bot.message_handler(commands=['temizle', 'clear'])
def cmd_clear(msg):
    queue_manager.clear_queue(msg.chat.id)
    bot.send_message(msg.chat.id, "🧹 <b>Müzik kuyruğu başarıyla temizlendi.</b>")

@bot.message_handler(func=lambda m: not m.text.startswith('/') and m.chat.type == 'private')
def on_private_text(msg):
    query = msg.text.strip()
    if len(query) > 1:
        handle_search_query(msg.chat.id, msg.message_id, query)

def handle_search_query(chat_id: int, message_id: int, query: str):
    search_msg = bot.send_message(chat_id, f"🔍 <b>'{query}'</b> YouTube'da aranıyor...", reply_to_message_id=message_id)
    try:
        results = downloader.search_tracks(query, limit=5)
        if not results:
            bot.edit_message_text(f"❌ <b>'{query}'</b> için sonuç bulunamadı. Lütfen farklı kelimeler deneyin.", chat_id, search_msg.message_id)
            return

        session_id = f"{chat_id}_{int(time.time()*1000)}"
        with _session_lock:
            _search_sessions[session_id] = results

        markup = types.InlineKeyboardMarkup()
        text_lines = [f"🎶 <b>'{query}' İçin Arama Sonuçları:</b>\n"]

        for idx, item in enumerate(results):
            dur = format_duration(item['duration'])
            text_lines.append(f"<b>{idx+1}.</b> {item['title']} - <i>{item['uploader']}</i> ({dur})")
            b_play = types.InlineKeyboardButton(f"▶️ {idx+1}. Çal / İndir", callback_data=f"play_{session_id}_{idx}")
            b_queue = types.InlineKeyboardButton(f"➕ {idx+1}. Kuyruğa Ekle", callback_data=f"queue_{session_id}_{idx}")
            markup.row(b_play, b_queue)

        markup.row(types.InlineKeyboardButton("❌ İptal", callback_data=f"cancel_{session_id}"))
        bot.edit_message_text("\n".join(text_lines), chat_id, search_msg.message_id, reply_markup=markup)

    except Exception as e:
        logger.error(f"Search error: {e}")
        bot.edit_message_text(f"❌ Arama sırasında hata oluştu:\n<code>{str(e)[:200]}</code>", chat_id, search_msg.message_id)

@bot.callback_query_handler(func=lambda call: call.data.startswith(("play_", "queue_", "cancel_", "btn_")))
def on_callback_query(call):
    data = call.data
    chat_id = call.message.chat.id

    if data == "btn_help":
        bot.answer_callback_query(call.id)
        cmd_help(call.message)
        return
    elif data == "btn_queue":
        bot.answer_callback_query(call.id)
        show_queue(chat_id)
        return

    parts = data.split("_")
    action = parts[0]
    session_id = f"{parts[1]}_{parts[2]}" if len(parts) >= 3 else ""

    if action == "cancel":
        bot.answer_callback_query(call.id, "Arama iptal edildi.")
        with _session_lock:
            _search_sessions.pop(session_id, None)
        try:
            bot.delete_message(chat_id, call.message.message_id)
        except Exception:
            pass
        return

    idx = int(parts[3]) if len(parts) >= 4 else 0
    with _session_lock:
        session = _search_sessions.get(session_id)

    if not session or idx >= len(session):
        bot.answer_callback_query(call.id, "⚠️ Bu arama oturumunun süresi dolmuş. Lütfen tekrar arayın.")
        return

    selected_track = session[idx]

    if action == "queue":
        pos = queue_manager.add_to_queue(chat_id, selected_track)
        bot.answer_callback_query(call.id, f"Kuyruğa eklendi! Sıra: #{pos}")
        bot.send_message(chat_id, f"➕ <b>Kuyruğa Eklendi (#{pos}):</b>\n🎵 {selected_track['title']} ({format_duration(selected_track['duration'])})")
    elif action == "play":
        bot.answer_callback_query(call.id, "İndirme başlatıldı...")
        try:
            bot.edit_message_reply_markup(chat_id, call.message.message_id, reply_markup=None)
        except Exception:
            pass
        execute_track_send(chat_id, selected_track)

# ----------------- DOWNLOAD & AUDIO DISPATCH -----------------

def trigger_direct_download(chat_id: int, query: str, reply_to: Optional[int] = None):
    status_msg = bot.send_message(chat_id, f"⏳ <b>'{query}'</b> hazırlanıyor ve indiriliyor...", reply_to_message_id=reply_to)
    def worker():
        try:
            file_path, title, uploader, duration, thumb_path = downloader.download_track(query)
            bot.edit_message_text(f"🚀 <b>'{title}'</b> gönderiliyor...", chat_id, status_msg.message_id)
            send_audio_file(chat_id, file_path, title, uploader, duration, thumb_path, reply_to)
            try:
                bot.delete_message(chat_id, status_msg.message_id)
            except Exception:
                pass
        except Exception as e:
            logger.error(f"Direct download error: {e}")
            bot.edit_message_text(f"❌ <b>Hata:</b> {str(e)[:250]}", chat_id, status_msg.message_id)

    threading.Thread(target=worker, daemon=True).start()

def execute_track_send(chat_id: int, track: Dict):
    status_msg = bot.send_message(chat_id, f"⏳ <b>'{track['title']}'</b> yüksek kalitede indiriliyor...")
    def worker():
        try:
            file_path, title, uploader, duration, thumb_path = downloader.download_track(track['url'], meta=track)
            bot.edit_message_text(f"🚀 <b>'{title}'</b> Telegram'a yükleniyor...", chat_id, status_msg.message_id)
            send_audio_file(chat_id, file_path, title, uploader, duration, thumb_path)
            try:
                bot.delete_message(chat_id, status_msg.message_id)
            except Exception:
                pass

            next_in_queue = queue_manager.get_queue(chat_id)
            if next_in_queue:
                markup = types.InlineKeyboardMarkup()
                markup.row(types.InlineKeyboardButton(f"⏭ Sıradakini Çal ({next_in_queue[0]['title'][:20]}...)", callback_data="btn_play_next"))
                bot.send_message(chat_id, f"📋 <i>Kuyrukta bekleyen {len(next_in_queue)} şarkı var.</i>", reply_markup=markup)

        except Exception as e:
            logger.error(f"Execute track error: {e}")
            bot.edit_message_text(f"❌ <b>Hata:</b> {str(e)[:250]}", chat_id, status_msg.message_id)

    threading.Thread(target=worker, daemon=True).start()

@bot.callback_query_handler(func=lambda call: call.data == "btn_play_next")
def on_btn_play_next(call):
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    next_track = queue_manager.pop_next(chat_id)
    if next_track:
        execute_track_send(chat_id, next_track)
    else:
        bot.send_message(chat_id, "ℹ️ Kuyrukta şarkı kalmadı.")

def send_audio_file(chat_id: int, file_path: str, title: str, uploader: str, duration: int, thumb_path: Optional[str] = None, reply_to: Optional[int] = None):
    markup = types.InlineKeyboardMarkup(row_width=4)
    b_prev = types.InlineKeyboardButton("⏮ Önceki", callback_data="btn_prev_track")
    b_pause = types.InlineKeyboardButton("⏸ Duraklat", callback_data="btn_toggle_pause")
    b_skip = types.InlineKeyboardButton("⏭ Sıradaki", callback_data="btn_play_next")
    b_queue = types.InlineKeyboardButton("📋 Kuyruk", callback_data="btn_queue")
    markup.add(b_prev, b_pause, b_skip, b_queue)

    caption = (
        f"🎵 <b>{title}</b>\n"
        f"👤 Sanatçı: <b>{uploader}</b>\n"
        f"⏱ Süre: <b>{format_duration(duration)}</b>\n"
        f"⚡ <b>Napster Müzik Botu</b> ile indirildi."
    )

    thumb_file = None
    if thumb_path and os.path.exists(thumb_path):
        try:
            thumb_file = open(thumb_path, 'rb')
        except Exception:
            thumb_file = None

    try:
        with open(file_path, 'rb') as audio_file:
            bot.send_audio(
                chat_id=chat_id,
                audio=audio_file,
                title=title,
                performer=uploader,
                duration=duration,
                thumb=thumb_file,
                caption=caption,
                reply_markup=markup,
                reply_to_message_id=reply_to
            )
    finally:
        if thumb_file:
            thumb_file.close()

@bot.callback_query_handler(func=lambda call: call.data == "btn_prev_track")
def on_btn_prev_track(call):
    chat_id = call.message.chat.id
    bot.answer_callback_query(call.id)
    prev_track = queue_manager.pop_previous(chat_id)
    if prev_track:
        execute_track_send(chat_id, prev_track)
    else:
        bot.send_message(chat_id, "ℹ️ Geçmişte parça bulunamadı.")

@bot.callback_query_handler(func=lambda call: call.data == "btn_toggle_pause")
def on_btn_toggle_pause(call):
    chat_id = call.message.chat.id
    if queue_manager.is_paused(chat_id):
        queue_manager.resume(chat_id)
        bot.answer_callback_query(call.id, "Devam ediliyor...")
        bot.send_message(chat_id, "▶️ <b>Oynatmaya devam ediliyor.</b>")
    else:
        queue_manager.pause(chat_id)
        bot.answer_callback_query(call.id, "Duraklatıldı.")
        bot.send_message(chat_id, "⏸ <b>Oynatma duraklatıldı.</b>")

def show_queue(chat_id: int):
    queue = queue_manager.get_queue(chat_id)
    if not queue:
        bot.send_message(chat_id, "📭 <b>Kuyruğunuz şu anda boş.</b>\nŞarkı eklemek için /ara veya /play kullanabilirsiniz.")
        return

    lines = [f"📋 <b>GÜNCEL ŞARKI KUYRUĞU ({len(queue)} Parça):</b>\n"]
    for idx, item in enumerate(queue):
        lines.append(f"<b>{idx+1}.</b> {item['title']} ({format_duration(item['duration'])})")

    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(
        types.InlineKeyboardButton("⏭ Sıradakini Çal", callback_data="btn_play_next"),
        types.InlineKeyboardButton("🧹 Kuyruğu Temizle", callback_data="btn_clear_queue")
    )
    bot.send_message(chat_id, "\n".join(lines), reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data == "btn_clear_queue")
def on_btn_clear_queue(call):
    bot.answer_callback_query(call.id, "Kuyruk temizlendi.")
    queue_manager.clear_queue(call.message.chat.id)
    try:
        bot.edit_message_text("🧹 <b>Kuyruk temizlendi.</b>", call.message.chat.id, call.message.message_id)
    except Exception:
        pass

if __name__ == '__main__':
    print("Napster Muzik Botu baslatiliyor...")
    try:
        print("Telegram polling baslatiliyor...")
        bot.infinity_polling(timeout=20, long_polling_timeout=20)
    except Exception as e:
        print(f"Polling error: {e}")
