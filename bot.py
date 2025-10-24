import os
import logging
from typing import Optional

from dotenv import load_dotenv
import httpx
from telegram import Update, BotCommand, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, CallbackQueryHandler, filters

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
API_BASE  = os.getenv("API_BASE", "http://127.0.0.1:8000")
APP_TZ    = os.getenv("APP_TZ", "America/Bogota")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("habit-bot")

# ---------- Helpers HTTP ----------
async def api_get(path: str, params: Optional[dict] = None):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get(f"{API_BASE}{path}", params=params)
        r.raise_for_status()
        return r.json()

async def api_post(path: str, json: Optional[dict] = None, params: Optional[dict] = None):
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(f"{API_BASE}{path}", json=json, params=params)
        r.raise_for_status()
        return r.json()

# ---------- Comandos ----------
async def iniciar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    try:
        await api_get(f"/users/{uid}")  # crea si no existe
    except Exception:
        logger.exception("Error upsert user")
        return await update.message.reply_text("⚠️ Error creando tu usuario.")
    name = update.effective_user.first_name or "amigo"
    await update.message.reply_text(_welcome_text(name))


def _welcome_text(name: str) -> str:
    """Texto de bienvenida centralizado para usar en /iniciar y respuestas generales."""
    return (
        f"🐧 ¡Hola {name}! Soy Pingo, tu pingüino ayudante para gestionar rachas 🌟\n\n"
        "🧭 Pingo te ayuda a crear y seguir hábitos con ánimo y emojis:\n"
        "📋 /listarhabitos - Pingo muestra tus hábitos\n"
        "➕ /agregarhabito <nombre> - Pingo crea un nuevo hábito para ti\n"
        "✅ /marcar <id|nombre> - Pingo marca el hábito como hecho hoy\n\n"
        "¡Prueba con /agregarhabito para darle a Pingo tu primer hábito! 🎯🐧"
    )


async def echo_or_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Responder a cualquier mensaje de texto no-comando con el mensaje de bienvenida de Pingo."""
    # Evitar respuestas a mensajes sin texto (ej. stickers) y a otros bots
    if not update.message or not update.message.text:
        return
    # No responder si es un comando (el filtro evita, pero doble check)
    if update.message.text.startswith("/"):
        return
    name = update.effective_user.first_name or "amigo"
    await update.message.reply_text(_welcome_text(name))

async def listarhabitos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    try:
        items = await api_get(f"/users/{uid}/exercise-habits")
    except Exception:
        logger.exception("Error listando")
        return await update.message.reply_text("⚠️ No pude listar tus hábitos.")
    if not items:
        return await update.message.reply_text("📝 Pingo dice: aún no tienes hábitos registrados. Usa /agregarhabito <nombre> y yo te animo a empezar 💪🐧")
    lines = [f"🐧 {it['id']}. {it['name']}\n   🔥 Racha: {it['streak']} días\n   📅 Último: {it['last_done'] or 'nunca'}" for it in items]
    await update.message.reply_text("📊 Pingo encontró estos hábitos:\n\n" + "\n\n".join(lines))

async def agregarhabito(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.args:
        return await update.message.reply_text("💡 Uso: /agregarhabito <nombre> — dile a Pingo cómo se llama tu hábito")
    name = " ".join(context.args)[:120]

    # Guardar acción pendiente y pedir confirmación al usuario para evitar ejecuciones accidentales
    context.user_data['pending'] = {'type': 'add', 'name': name}
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Confirmar", callback_data="confirm"), InlineKeyboardButton("❌ Cancelar", callback_data="cancel")]
    ])
    return await update.message.reply_text(f"Pingo va a crear el hábito:\n\n🆔 ? - {name}\n\n¿Confirmas?", reply_markup=keyboard)

async def marcar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not context.args:
        return await update.message.reply_text("💡 Uso: /marcar <id|nombre> — di el id o nombre y Pingo lo marcará como hecho")
    arg = " ".join(context.args).strip()

    # Guardar acción pendiente y pedir confirmación al usuario
    context.user_data['pending'] = {'type': 'mark', 'arg': arg}
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Confirmar", callback_data="confirm"), InlineKeyboardButton("❌ Cancelar", callback_data="cancel")]
    ])
    return await update.message.reply_text(f"Pingo marcará como hecho:\n\n{arg}\n\n¿Confirmas?", reply_markup=keyboard)


async def _handle_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja confirmaciones desde botones inline. Lee la acción pendiente en context.user_data y la ejecuta."""
    query = update.callback_query
    await query.answer()
    pending = context.user_data.get('pending')
    if not pending:
        return await query.edit_message_text("No hay ninguna acción pendiente.")

    if query.data == 'cancel':
        context.user_data.pop('pending', None)
        return await query.edit_message_text("❌ Acción cancelada. Si quieres, intenta de nuevo.")

    uid = update.effective_user.id
    try:
        if pending['type'] == 'add':
            name = pending['name']
            habit = await api_post(f"/users/{uid}/exercise-habits", json={"name": name, "kind": "general"})
            context.user_data.pop('pending', None)
            return await query.edit_message_text(f"🎉 ¡Listo! Pingo añadió tu hábito ✨\n🆔 {habit['id']}. {habit['name']}\n\n🐧 Pingo te acompañará para mantener la racha. ¡A por ello! 💪")

        elif pending['type'] == 'mark':
            arg = pending['arg']
            if str(arg).isdigit():
                habit = await api_post(f"/users/{uid}/exercise-habits/{int(arg)}/done", params={"tz": APP_TZ})
            else:
                habit = await api_post(f"/users/{uid}/exercise-habits:done-by-name", json={"name": arg}, params={"tz": APP_TZ})

            # Preparar mensajes de logros especiales (reusar la misma lógica que antes)
            streak = habit['streak']
            achievement_msg = ""
            if streak % 365 == 0:
                años = streak // 365
                achievement_msg = f"\n\n🎉🐧 ¡Pingo aplaude! ¡{'UN' if años == 1 else str(años)} {'AÑO' if años == 1 else 'AÑOS'} {'COMPLETO' if años == 1 else 'COMPLETOS'}! 🎊\nTu dedicación es legendaria — Pingo está orgulloso 🏅"
            elif streak % 90 == 0:
                trimestres = streak // 90
                achievement_msg = f"\n\n🎉🐧 ¡Bravo! ¡{trimestres * 3} meses de constancia! 🎊\nPingo celebra tu constancia — esto ya es rutina y se nota 💪"
            elif streak % 30 == 0:
                meses = streak // 30
                achievement_msg = f"\n\n🎉🐧 ¡Genial! ¡{meses} {'mes' if meses == 1 else 'meses'} de dedicación! 🎊\nPingo te felicita por cada paso — sigue así 💫"

            streak_msg = "🏆" if streak >= 7 else "🔥"
            base_msg = f"✅ ¡Pingo celebra! Has completado tu hábito hoy\n{streak_msg} Racha actual: {streak} días\n📅 Último: {habit['last_done']}"
            context.user_data.pop('pending', None)
            return await query.edit_message_text(f"{base_msg}{achievement_msg}\n\n🐧💪 Pingo sigue animándote — ¡no pares ahora!")

    except Exception:
        context.user_data.pop('pending', None)
        return await query.edit_message_text("⚠️ Ocurrió un error al procesar la acción. Intenta de nuevo más tarde.")

# ---------- Main síncrono ----------
def main():
    if not BOT_TOKEN:
        raise RuntimeError("Falta BOT_TOKEN en .env")

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # Menú de comandos
    commands = [
        BotCommand("iniciar", "Iniciar el bot"),
        BotCommand("listarhabitos", "Listar hábitos"),
        BotCommand("agregarhabito", "Crear hábito"),
        BotCommand("marcar", "Marcar hecho hoy"),
    ]
    # set_my_commands es coroutine; PTB la ejecuta internamente al iniciar con run_polling()
    app.bot_data["startup_commands"] = commands  # guardamos para setear luego

    app.add_handler(CommandHandler("iniciar", iniciar))
    app.add_handler(CommandHandler("listarhabitos", listarhabitos))
    app.add_handler(CommandHandler("agregarhabito", agregarhabito))
    app.add_handler(CommandHandler("marcar", marcar))
    # Handler para confirmar acciones (crear/marcar) vía botones inline
    app.add_handler(CallbackQueryHandler(_handle_confirm_callback))
    # Responder a cualquier mensaje de texto que no sea comando con el saludo de Pingo
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), echo_or_welcome))

    # Hook sencillo para setear comandos al arrancar
    async def _post_init(_app):
        await _app.bot.set_my_commands(_app.bot_data["startup_commands"])
    app.post_init = _post_init

    app.run_polling()  # <<-- SIN await, SIN asyncio.run

if __name__ == "__main__":
    main()