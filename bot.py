import json
import os
import random
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
)

# Servidor HTTP mínimo para mantener activo el servicio en plataformas tipo Render
class _Ping(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"OK")

    def log_message(self, *args):
        pass


threading.Thread(
    target=lambda: HTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), _Ping).serve_forever(),
    daemon=True,
).start()

TOKEN = os.environ.get("BOT_TOKEN", "PON_AQUI_TU_TOKEN_NUEVO")
ADMIN_IDS = {123456789}  # Cambia este número por tu ID real de Telegram
ESTADO_FILE = "estado_juegos.json"
META_PASOS = 5

PREGUNTAS_TRIVIAL = [
    {
        "pregunta": "¿En qué país se ambienta originalmente la serie El juego del calamar?",
        "opciones": ["Japón", "Corea del Sur", "China", "Tailandia"],
        "correcta": 1,
    },
    {
        "pregunta": "¿Cuántos planetas tiene el Sistema Solar?",
        "opciones": ["7", "8", "9", "10"],
        "correcta": 1,
    },
    {
        "pregunta": "¿Cuál es el océano más grande del planeta?",
        "opciones": ["Atlántico", "Índico", "Pacífico", "Ártico"],
        "correcta": 2,
    },
    {
        "pregunta": "¿Qué elemento químico tiene el símbolo 'O'?",
        "opciones": ["Oro", "Osmio", "Oxígeno", "Oganesón"],
        "correcta": 2,
    },
]

# Partidas activas del juego de parejas por chat_id
partidas_parejas: dict[int, dict] = {}


def cargar_estado() -> dict:
    hoy = str(date.today())
    if os.path.exists(ESTADO_FILE):
        try:
            with open(ESTADO_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("fecha") == hoy:
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "fecha": hoy,
        "eliminados_hoy": [],
        "juego_activo": False,
        "luz_verde": False,
        "chat_id": None,
        "progreso": {},
    }


def guardar_estado(data: dict) -> None:
    data["fecha"] = str(date.today())
    with open(ESTADO_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def teclado_avance() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("🏃 Avanzar", callback_data="avanzar_luz")]]
    )


# --- JUEGO PRINCIPAL: LUZ ROJA, LUZ VERDE ---
async def ciclo_luces(context: ContextTypes.DEFAULT_TYPE) -> None:
    estado = cargar_estado()
    if not estado.get("juego_activo") or not estado.get("chat_id"):
        return

    nueva_luz_verde = not estado.get("luz_verde", False)
    estado["luz_verde"] = nueva_luz_verde
    guardar_estado(estado)

    if nueva_luz_verde:
        texto = "🟢 **LUZ VERDE** — ¡Pulsa **Avanzar** rápido antes de que se ponga roja!"
        espera = random.uniform(2.0, 4.0)
    else:
        texto = "🔴 **LUZ ROJA** — ¡Quieto! Si pulsas ahora, quedas eliminado del juego principal de hoy."
        espera = random.uniform(2.5, 4.5)

    await context.bot.send_message(
        chat_id=estado["chat_id"],
        text=texto,
        parse_mode="Markdown",
        reply_markup=teclado_avance(),
    )

    context.job_queue.run_once(ciclo_luces, when=espera, name="ciclo_luces_job")


async def lanzar_luz_verde(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or user.id not in ADMIN_IDS:
        await update.message.reply_text("Solo el Jefe puede lanzar el juego principal.")
        return

    estado = cargar_estado()
    estado["juego_activo"] = True
    estado["luz_verde"] = True
    estado["chat_id"] = chat.id
    estado["progreso"] = {}
    guardar_estado(estado)

    await update.message.reply_text(
        "Jugadores, el juego está a punto de empezar. Hoy jugaremos a **Luz Roja, Luz Verde**.\n\n"
        f"Objetivo: llegar a **{META_PASOS} avances**. Si avanzas en **Luz Roja**, quedas eliminado del juego principal de hoy.",
        parse_mode="Markdown",
    )

    for job in context.job_queue.get_jobs_by_name("ciclo_luces_job"):
        job.schedule_removal()

    await update.message.reply_text(
        "🟢 **LUZ VERDE** — ¡Ya podéis empezar a pulsar **Avanzar**!",
        parse_mode="Markdown",
        reply_markup=teclado_avance(),
    )
    context.job_queue.run_once(ciclo_luces, when=random.uniform(2.5, 4.0), name="ciclo_luces_job")


async def boton_avanzar(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.from_user:
        return

    estado = cargar_estado()
    uid = str(query.from_user.id)
    nombre = query.from_user.mention_html()

    if not estado.get("juego_activo"):
        await query.answer("Ahora mismo no hay un juego principal activo.", show_alert=True)
        return

    if query.from_user.id in estado.get("eliminados_hoy", []):
        await query.answer(
            "Ya fuiste eliminado del juego principal de hoy. Podrás volver a intentarlo mañana.",
            show_alert=True,
        )
        return

    if not estado.get("luz_verde", False):
        if query.from_user.id not in estado["eliminados_hoy"]:
            estado["eliminados_hoy"].append(query.from_user.id)
        estado["progreso"].pop(uid, None)
        guardar_estado(estado)
        await query.answer("🔴 ¡Te moviste en Luz Roja! Eliminado por hoy.", show_alert=True)
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=f"💀 {nombre} se movió en **LUZ ROJA** y queda eliminado del juego principal de hoy.",
            parse_mode="HTML",
        )
        return

    pasos = estado["progreso"].get(uid, 0) + 1
    estado["progreso"][uid] = pasos
    guardar_estado(estado)

    if pasos >= META_PASOS:
        estado["juego_activo"] = False
        estado["luz_verde"] = False
        guardar_estado(estado)
        for job in context.job_queue.get_jobs_by_name("ciclo_luces_job"):
            job.schedule_removal()

        await query.answer("🏆 ¡Has llegado primero!", show_alert=True)
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=(
                f"🏆 Enhorabuena {nombre}, hoy estás en **primera posición**.\n"
                "Para saber cuál es tu premio, habla con el Jefe."
            ),
            parse_mode="HTML",
        )
    else:
        await query.answer(f"🟢 ¡Avanzas! ({pasos}/{META_PASOS})", show_alert=False)


async def cerrar_juego(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user or user.id not in ADMIN_IDS:
        return

    estado = cargar_estado()
    estado["juego_activo"] = False
    estado["luz_verde"] = False
    guardar_estado(estado)
    for job in context.job_queue.get_jobs_by_name("ciclo_luces_job"):
        job.schedule_removal()

    if estado.get("progreso"):
        ganador_uid, max_pasos = max(estado["progreso"].items(), key=lambda x: x[1])
        await update.message.reply_text(
            f"🛑 Ronda cerrada por el Jefe. Líder con {max_pasos} avances: ID <code>{ganador_uid}</code>.\n"
            "Enhorabuena, hoy estás en primera posición. Para saber cuál es tu premio, habla con el Jefe.",
            parse_mode="HTML",
        )
    else:
        await update.message.reply_text("🛑 Juego principal detenido sin ganador registrado.")


# --- JUEGO SECUNDARIO 1: TRIVIAL ---
async def trivial(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    idx_pregunta = random.randrange(len(PREGUNTAS_TRIVIAL))
    item = PREGUNTAS_TRIVIAL[idx_pregunta]

    botones = [
        [InlineKeyboardButton(opcion, callback_data=f"triv|{idx_pregunta}|{i}")]
        for i, opcion in enumerate(item["opciones"])
    ]
    await update.message.reply_text(
        f"🧠 **TRIVIAL**\n\n{item['pregunta']}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(botones),
    )


async def boton_trivial(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    _, idx_str, elegida_str = query.data.split("|")
    item = PREGUNTAS_TRIVIAL[int(idx_str)]
    elegida = int(elegida_str)
    correcta = item["correcta"]

    if elegida == correcta:
        await query.answer("¡Correcto! Muy bien jugado.", show_alert=True)
        await query.edit_message_text(
            f"🧠 **TRIVIAL**\n\n{item['pregunta']}\n\n✅ {query.from_user.first_name} acertó: **{item['opciones'][correcta]}**",
            parse_mode="Markdown",
        )
    else:
        await query.answer(
            f"Fallaste. La respuesta correcta era: {item['opciones'][correcta]}",
            show_alert=True,
        )


# --- JUEGO SECUNDARIO 2: JUEGO DE LAS PAREJAS ---
def construir_teclado_parejas(partida: dict) -> InlineKeyboardMarkup:
    cartas = partida["cartas"]
    descubiertas = set(partida["descubiertas"])
    abiertas = partida["abiertas"]

    filas = []
    for fila in range(2):
        botones_fila = []
        for col in range(3):
            idx = fila * 3 + col
            if idx in descubiertas:
                texto = f"✅ {cartas[idx]}"
            elif idx in abiertas:
                texto = cartas[idx]
            else:
                texto = "❓"
            botones_fila.append(InlineKeyboardButton(texto, callback_data=f"par|{idx}"))
        filas.append(botones_fila)
    return InlineKeyboardMarkup(filas)


async def parejas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    simbolos = ["🦑", "🎭", "🥃"] * 2
    random.shuffle(simbolos)

    partida = {
        "cartas": simbolos,
        "descubiertas": [],
        "abiertas": [],
    }
    partidas_parejas[chat_id] = partida

    await update.message.reply_text(
        "🃏 **JUEGO DE LAS PAREJAS**\nEncuentra las 3 parejas (`🦑`, `🎭`, `🥃`). ¡Toca dos cartas!",
        parse_mode="Markdown",
        reply_markup=construir_teclado_parejas(partida),
    )


async def boton_parejas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not query.message:
        return

    chat_id = query.message.chat_id
    partida = partidas_parejas.get(chat_id)
    if not partida:
        await query.answer("Esta partida ya terminó. Usa /parejas para empezar otra.", show_alert=True)
        return

    idx = int(query.data.split("|")[1])
    if idx in partida["descubiertas"] or idx in partida["abiertas"]:
        await query.answer("Esa carta ya está abierta.")
        return

    # Si había 2 cartas abiertas de un intento anterior que no coincidieron, se cierran antes de abrir una nueva
    if len(partida["abiertas"]) == 2:
        partida["abiertas"] = []

    partida["abiertas"].append(idx)

    if len(partida["abiertas"]) == 2:
        i1, i2 = partida["abiertas"]
        if partida["cartas"][i1] == partida["cartas"][i2]:
            partida["descubiertas"].extend([i1, i2])
            partida["abiertas"] = []
            await query.answer("🎉 ¡Pareja encontrada!")
        else:
            await query.answer(f"No coinciden: {partida['cartas'][i1]} y {partida['cartas'][i2]}")

    if len(partida["descubiertas"]) == len(partida["cartas"]):
        partidas_parejas.pop(chat_id, None)
        await query.edit_message_text(
            f"🃏 **JUEGO DE LAS PAREJAS**\n\n🏆 ¡Todas las parejas encontradas! Último movimiento de **{query.from_user.first_name}**.",
            parse_mode="Markdown",
        )
        return

    await query.edit_message_reply_markup(reply_markup=construir_teclado_parejas(partida))

async def start(update, context):
    mensaje = (
        "¡Bienvenido a Salajuegos!\n\n"
        "Comandos disponibles:\n"
        "• /trivial - Jugar al trivial\n"
        "• /parejas - Juego de las parejas\n"
        "• /puntos - Ver tus puntos acumulados"
    )
    await update.message.reply_text(mensaje)

async def puntos(update, context):
    estado = cargar_estado()  # Usa tu función actual de carga
    user_id = str(update.effective_user.id)
    nombre = update.effective_user.first_name or "Jugador"

    # Ajusta la clave según cómo guardes los puntos dentro de `estado`
    # Por ejemplo, si usas estado.get("puntos", {}).get(user_id, 0):
    mis_puntos = estado.get("puntos", {}).get(user_id, 0)

    await update.message.reply_text(
        f"{nombre}, tienes {mis_puntos} puntos acumulados."
    )

def main() -> None:
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("luzverde", lanzar_luz_verde))
    app.add_handler(CommandHandler("cerrar_juego", cerrar_juego))
    app.add_handler(CommandHandler("trivial", trivial))
    app.add_handler(CommandHandler("parejas", parejas))
    app.add_handler(CallbackQueryHandler(boton_avanzar, pattern="^avanzar_luz$"))
    app.add_handler(CallbackQueryHandler(boton_trivial, pattern=r"^triv\|\d+\|\d+$"))
    app.add_handler(CallbackQueryHandler(boton_parejas, pattern=r"^par\|\d+$"))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("puntos", puntos))
    app.run_polling()


if __name__ == "__main__":
    main()
