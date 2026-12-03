import os

# Configuraciones previas a la carga de librerías (cero advertencias y cámara rápida)
os.environ["TF_ENABLE_ONEDNN_OPTS"] = "0"
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "2"
os.environ["OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"] = "0"

import asyncio
import csv
import ctypes
from datetime import datetime
import json
import math
import struct
import subprocess
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import urllib.request
import wave
import numpy as np
from PIL import Image, ImageOps, ImageTk

try:
    import winsound
    WINSOUND_DISPONIBLE = True
except ImportError:
    WINSOUND_DISPONIBLE = False

try:
    import cv2
    OPENCV_DISPONIBLE = True
except ImportError:
    OPENCV_DISPONIBLE = False

CARPETA_BASE = os.path.dirname(os.path.abspath(__file__))
RUTA_ETIQUETAS = os.path.join(CARPETA_BASE, "labels.txt")

# (Opcional) Si clonas la voz exacta de J.A.R.V.I.S. en ElevenLabs, coloca aquí tus claves:
ELEVENLABS_API_KEY = ""
ELEVENLABS_VOICE_ID = ""

# Perfiles neuronales masculinos calibrados estilo J.A.R.V.I.S.
PERFILES_VOZ_JARVIS = {
    "MX": {"etiqueta": "JARVIS MX", "voz": "es-MX-JorgeNeural", "pitch": "-16Hz", "rate": "-3%"},
    "ES": {"etiqueta": "JARVIS ES", "voz": "es-ES-AlvaroNeural", "pitch": "-15Hz", "rate": "-4%"},
}

# Paleta Industrial / J.A.R.V.I.S. HUD
BG_MAIN = "#070b14"
BG_CARD = "#0f172a"
BG_ELEVATED = "#1e293b"
BORDER_SUBTLE = "#263449"
ACCENT_CYAN = "#06b6d4"
ACCENT_GOLD = "#f59e0b"
ACCENT_BLUE = "#0284c7"
TEXT_PRIMARY = "#f8fafc"
TEXT_SECONDARY = "#94a3b8"
TEXT_MUTED = "#64748b"

VEREDICTOS = {
    "buen_estado": {
        "titulo": "APROBADO • CABLE UTP COMPLETO Y ÓPTIMO",
        "corto": "Buen Estado",
        "color": "#10b981",
        "bg_tint": "#064e3b",
        "razon_tecnica": (
            "Los filtros convolucionales confirmaron continuidad íntegra en el recubrimiento "
            "polimérico (sin cortes ni aplastamientos) y la presencia geométrica del conector "
            "RJ45 correctamente ponchado en su extremo."
        ),
        "uso_laboratorio": (
            "APTO PARA PRÁCTICAS DE LABORATORIO: Puede conectarse de inmediato entre switches, "
            "routers, patch panels y estaciones de trabajo sin riesgo de pérdida de paquetes."
        ),
    },
    "danado_defectuoso": {
        "titulo": "RECHAZADO • CABLE DAÑADO / MAL ESTADO",
        "corto": "Mal Estado",
        "color": "#ef4444",
        "bg_tint": "#7f1d1d",
        "razon_tecnica": (
            "La red neuronal detectó discontinuidad física en el aislamiento exterior, "
            "perforaciones, deformación severa o exposición lateral de los hilos internos de cobre."
        ),
        "uso_laboratorio": (
            "NO APTO PARA LABORATORIO: Provocará fallos en Capa 1, atenuación de señal, "
            "diafonía (NEXT) o posibles cortocircuitos en puertos de red. Debe reemplazarse."
        ),
    },
    "incompleto": {
        "titulo": "REINSPECCIÓN • CABLE INCOMPLETO (SIN RJ45)",
        "corto": "Incompleto",
        "color": "#f59e0b",
        "bg_tint": "#78350f",
        "razon_tecnica": (
            "Se identificaron los ocho hilos conductores trenzados expuestos en la terminación "
            "axial del cable, lo cual indica que aún le falta el ponchado del conector RJ45 "
            "o presenta destrenzado excesivo."
        ),
        "uso_laboratorio": (
            "REQUIERE TERMINACIÓN: Ordene los pares según la norma TIA/EIA-568A o 568B "
            "(manteniendo el destrenzado menor a 1.3 cm) y crimpe el conector RJ45 antes de usarlo."
        ),
    },
    "cable_desconocido": {
        "titulo": "FUERA DE DOMINIO • NO ES UN CABLE UTP",
        "corto": "No es cable UTP",
        "color": "#64748b",
        "bg_tint": "#1e293b",
        "razon_tecnica": (
            "La imagen analizada no presenta los patrones estructurales de par trenzado ni "
            "conectores RJ45, o bien la certeza obtenida quedó por debajo del umbral calibrado."
        ),
        "uso_laboratorio": (
            "MUESTRA NO VÁLIDA: Asegúrese de colocar un cable Ethernet UTP frente al visor "
            "con buena iluminación y enfoque antes de ejecutar el escáner."
        ),
    },
}

ALIAS_CLASES = {
    "buen_estado": "buen_estado",
    "mal_estado": "danado_defectuoso",
    "danado_defectuoso": "danado_defectuoso",
    "incompleto": "incompleto",
    "no_es_un_cable_utp": "cable_desconocido",
    "cable_desconocido": "cable_desconocido",
}


class MotorVozJarvis:
    """Motor de voz neuronal exclusivo (sin superposición) calibrado estilo J.A.R.V.I.S."""

    def __init__(self, on_estado_cambio=None):
        self.activa = True
        self.hablando = False
        self.on_estado_cambio = on_estado_cambio
        self.perfil_actual = "MX"
        self.ultimo_mensaje = ""

        self._speech_id = 0
        self._cancel_event = threading.Event()
        self._play_lock = threading.Lock()
        self._ruta_chime = os.path.join(tempfile.gettempdir(), "jarvis_hud_chime.wav")
        self._crear_chime_hud()

    def _crear_chime_hud(self):
        try:
            sample_rate = 22050
            duracion = 0.11
            n_samples = int(sample_rate * duracion)
            with wave.open(self._ruta_chime, "w") as wav_file:
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(sample_rate)
                frames = bytearray()
                for i in range(n_samples):
                    t = i / sample_rate
                    env = math.sin(math.pi * (i / n_samples))
                    frec = 740.0 + (420.0 * (i / n_samples))
                    val = int(32767 * 0.10 * env * math.sin(2 * math.pi * frec * t))
                    frames.extend(struct.pack("<h", val))
                wav_file.writeframes(bytes(frames))
        except Exception:
            pass

    def _reproducir_chime(self):
        if WINSOUND_DISPONIBLE and os.path.exists(self._ruta_chime):
            try:
                winsound.PlaySound(
                    self._ruta_chime,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except Exception:
                pass

    def alternar_perfil(self):
        self.perfil_actual = "ES" if self.perfil_actual == "MX" else "MX"
        return PERFILES_VOZ_JARVIS[self.perfil_actual]["etiqueta"]

    def hablar(self, texto):
        self.ultimo_mensaje = texto
        self._speech_id += 1
        solicitud_id = self._speech_id
        self._cancel_event.set()

        if not self.activa or not texto.strip():
            self._notificar(False)
            return

        threading.Thread(
            target=self._procesar_voz_serial,
            args=(texto, solicitud_id),
            daemon=True,
        ).start()

    def detener(self):
        self._speech_id += 1
        self._cancel_event.set()
        self._notificar(False)

    def _notificar(self, estado):
        self.hablando = estado
        if self.on_estado_cambio:
            try:
                self.on_estado_cambio(estado)
            except Exception:
                pass

    def _reproducir_mp3_controlado(self, ruta_archivo, solicitud_id):
        alias = f"jarvis_voice_{solicitud_id}"
        winmm = ctypes.windll.winmm
        buffer_estado = ctypes.create_unicode_buffer(32)

        winmm.mciSendStringW(
            f'open "{ruta_archivo}" type mpegvideo alias {alias}',
            None, 0, None
        )
        winmm.mciSendStringW(f"play {alias}", None, 0, None)

        try:
            while not self._cancel_event.is_set() and solicitud_id == self._speech_id:
                winmm.mciSendStringW(f"status {alias} mode", buffer_estado, 31, None)
                if buffer_estado.value.lower() != "playing":
                    break
                time.sleep(0.04)
        finally:
            winmm.mciSendStringW(f"stop {alias}", None, 0, None)
            winmm.mciSendStringW(f"close {alias}", None, 0, None)

    def _generar_elevenlabs(self, texto, ruta_salida):
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
        datos = json.dumps({
            "text": texto,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.72, "similarity_boost": 0.88},
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=datos,
            headers={
                "xi-api-key": ELEVENLABS_API_KEY,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            with open(ruta_salida, "wb") as f:
                f.write(resp.read())

    def _generar_edge_tts(self, texto, ruta_salida):
        import edge_tts

        cfg = PERFILES_VOZ_JARVIS[self.perfil_actual]

        async def _sintetizar():
            comunicador = edge_tts.Communicate(
                texto,
                voice=cfg["voz"],
                rate=cfg["rate"],
                pitch=cfg["pitch"],
            )
            await comunicador.save(ruta_salida)

        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(_sintetizar())
        finally:
            loop.close()

    def _procesar_voz_serial(self, texto, solicitud_id):
        with self._play_lock:
            if solicitud_id != self._speech_id or not self.activa:
                return

            self._cancel_event.clear()
            ruta_mp3 = os.path.join(
                tempfile.gettempdir(), f"jarvis_utp_{solicitud_id}.mp3"
            )

            try:
                if ELEVENLABS_API_KEY.strip() and ELEVENLABS_VOICE_ID.strip():
                    self._generar_elevenlabs(texto, ruta_mp3)
                else:
                    self._generar_edge_tts(texto, ruta_mp3)

                if self._cancel_event.is_set() or solicitud_id != self._speech_id:
                    return

                if os.path.exists(ruta_mp3) and os.name == "nt":
                    self._reproducir_chime()
                    self._notificar(True)
                    self._reproducir_mp3_controlado(ruta_mp3, solicitud_id)
            except Exception:
                if not self._cancel_event.is_set() and solicitud_id == self._speech_id:
                    self._reproducir_chime()
                    self._notificar(True)
                    self._ejecutar_tts_offline(texto, solicitud_id)
            finally:
                if solicitud_id == self._speech_id:
                    self._notificar(False)
                if os.path.exists(ruta_mp3):
                    try:
                        os.remove(ruta_mp3)
                    except Exception:
                        pass

    def _ejecutar_tts_offline(self, texto, solicitud_id):
        texto_seguro = (
            texto.replace("&", " y ")
            .replace("<", " ")
            .replace(">", " ")
            .replace('"', "")
            .replace("'", "")
        )
        ps_script = f"""
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voices = $synth.GetInstalledVoices() | Where-Object {{ $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'es-*' }}
$maleVoice = $voices | Where-Object {{ $_.VoiceInfo.Gender -eq 'Male' }} | Select-Object -First 1
if ($maleVoice) {{ $synth.SelectVoice($maleVoice.VoiceInfo.Name) }}
$synth.Volume = 100
$ssml = '<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="es-MX"><prosody pitch="-26%" rate="-4%">{texto_seguro}</prosody></speak>'
try {{ $synth.SpeakSsml($ssml) }} catch {{ $synth.Speak("{texto_seguro}") }}
"""
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            while proc.poll() is None:
                if self._cancel_event.is_set() or solicitud_id != self._speech_id:
                    proc.terminate()
                    break
                time.sleep(0.05)
        except Exception:
            pass


class NetGuardJarvisApp:

    def __init__(self, root):
        self.root = root
        self.root.title("J.A.R.V.I.S. • Estación Inteligente de Diagnóstico UTP (Capa 1)")
        self.root.geometry("1260x730")
        self.root.minsize(1160, 680)
        self.root.configure(bg=BG_MAIN)

        # Datos del operador y asistente
        self.nombre_usuario = ""
        self.angulo_core = 0
        self.jarvis_hablando = False
        self.voz = MotorVozJarvis(on_estado_cambio=self._actualizar_estado_voz)

        # Estado del modelo neuronal
        self.modelo_keras = None
        self.interprete_tflite = None
        self.tipo_modelo = None
        self.etiquetas = []
        self.umbral_var = tk.DoubleVar(value=60.0)

        # Estado visual y cámara
        self.ruta_imagen = None
        self.imagen_pil_actual = None
        self.imagen_tk = None
        self.escaneando = False
        self.pos_linea = 18
        self.direccion_linea = 7

        self.camara_activa = False
        self._camara_conectando = False
        self._lock_camara = threading.Lock()
        self.cap = None
        self.frame_camara_rgb = None
        self._frame_vista_pil = None
        self._nuevo_frame = False
        self._id_img_visor = None
        self.rotacion_camara = 0

        # Métricas y bitácora
        self.total_escaneados = 0
        self.total_aprobados = 0
        self.total_alertas = 0
        self.historial_registros = []
        self.ultimas_predicciones = None

        self._configurar_estilos_ttk()
        self._construir_interfaz()
        self._animar_nucleo_jarvis()
        self._cargar_modelo_tm()

        self.root.protocol("WM_DELETE_WINDOW", self._al_cerrar)
        self.root.after(600, self._iniciar_protocolo_bienvenida)

    def _configurar_estilos_ttk(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background=BG_CARD,
            foreground=TEXT_PRIMARY,
            fieldbackground=BG_CARD,
            borderwidth=0,
            rowheight=23,
            font=("Consolas", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=BG_ELEVATED,
            foreground=ACCENT_CYAN,
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Treeview", background=[("selected", "#0369a1")])

    def _construir_interfaz(self):
        # ================= BARRA SUPERIOR =================
        header = tk.Frame(
            self.root, bg=BG_CARD, height=58,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        header.pack(fill="x", padx=12, pady=(10, 8))
        header.pack_propagate(False)

        izq_hdr = tk.Frame(header, bg=BG_CARD)
        izq_hdr.pack(side="left", padx=14)

        tk.Label(
            izq_hdr,
            text="J.A.R.V.I.S.  //  ESTACIÓN DE CONTROL DE CALIDAD DE CABLEADO UTP",
            font=("Segoe UI", 12, "bold"),
            bg=BG_CARD,
            fg=TEXT_PRIMARY,
        ).pack(anchor="w")

        tk.Label(
            izq_hdr,
            text="Asistente Neuronal de Capa 1 • CNN MobileNet + Clasificación Softmax + Umbralización",
            font=("Segoe UI", 9),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
        ).pack(anchor="w")

        der_hdr = tk.Frame(header, bg=BG_CARD)
        der_hdr.pack(side="right", padx=14)

        self.btn_perfil_voz = tk.Button(
            der_hdr,
            text="🎙️ TIMBRE: JARVIS MX",
            font=("Consolas", 9, "bold"),
            bg=BG_ELEVATED,
            fg=ACCENT_GOLD,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
            command=self._cambiar_timbre_voz,
        )
        self.btn_perfil_voz.pack(side="left", padx=(0, 8))

        self.btn_voz = tk.Button(
            der_hdr,
            text="🔊 VOZ: ACTIVA",
            font=("Consolas", 9, "bold"),
            bg=BG_ELEVATED,
            fg=ACCENT_CYAN,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            padx=10,
            pady=5,
            cursor="hand2",
            command=self._alternar_voz,
        )
        self.btn_voz.pack(side="left", padx=(0, 8))

        self.badge_modelo = tk.Label(
            der_hdr,
            text="● CARGANDO RED...",
            font=("Consolas", 9, "bold"),
            bg=BG_ELEVATED,
            fg="#fbbf24",
            padx=10,
            pady=5,
        )
        self.badge_modelo.pack(side="left")

        # ================= ÁREA SUPERIOR DE 3 COLUMNAS =================
        top_grid = tk.Frame(self.root, bg=BG_MAIN)
        top_grid.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        top_grid.columnconfigure(0, weight=4)
        top_grid.columnconfigure(1, weight=4)
        top_grid.columnconfigure(2, weight=4)
        top_grid.rowconfigure(0, weight=1)

        # ---------------- COLUMNA 1 (IZQUIERDA): VISOR ÓPTICO ----------------
        col_visor = tk.Frame(
            top_grid, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        col_visor.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        hdr_v = tk.Frame(col_visor, bg=BG_CARD)
        hdr_v.pack(fill="x", padx=12, pady=(10, 4))

        tk.Label(
            hdr_v,
            text="1. VISOR DE ESCÁNER UTP",
            font=("Segoe UI", 10, "bold"),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
        ).pack(side="left")

        self.lbl_latencia = tk.Label(
            hdr_v,
            text="LATENCIA: -- ms",
            font=("Consolas", 9),
            bg=BG_CARD,
            fg=TEXT_MUTED,
        )
        self.lbl_latencia.pack(side="right")

        self.canvas = tk.Canvas(
            col_visor,
            width=370,
            height=245,
            bg="#04070e",
            highlightthickness=1,
            highlightbackground="#1e293b",
        )
        self.canvas.pack(padx=12, pady=4)
        self._dibujar_hud_base(
            "Ingrese su nombre en el panel central\ny luego cargue la imagen del cable UTP"
        )

        # Botones de imagen / lote / cámara / rotar
        frame_btns = tk.Frame(col_visor, bg=BG_CARD)
        frame_btns.pack(fill="x", padx=12, pady=(8, 4))
        frame_btns.columnconfigure((0, 1, 2, 3), weight=1)

        self.btn_cargar = tk.Button(
            frame_btns,
            text="📁 Imagen",
            font=("Segoe UI", 9, "bold"),
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            pady=7,
            cursor="hand2",
            command=self.cargar_imagen,
        )
        self.btn_cargar.grid(row=0, column=0, sticky="ew", padx=(0, 3))

        self.btn_lote = tk.Button(
            frame_btns,
            text="🗂️ Lote",
            font=("Segoe UI", 9, "bold"),
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            pady=7,
            cursor="hand2",
            command=self.escanear_carpeta_lote,
        )
        self.btn_lote.grid(row=0, column=1, sticky="ew", padx=3)

        self.btn_camara = tk.Button(
            frame_btns,
            text="📷 Cámara",
            font=("Segoe UI", 9, "bold"),
            bg=BG_ELEVATED,
            fg=ACCENT_CYAN,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            pady=7,
            cursor="hand2",
            command=self.alternar_camara,
        )
        self.btn_camara.grid(row=0, column=2, sticky="ew", padx=3)

        self.btn_rotar = tk.Button(
            frame_btns,
            text="🔄 Rotar",
            font=("Segoe UI", 9, "bold"),
            bg=BG_ELEVATED,
            fg=TEXT_SECONDARY,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            pady=7,
            cursor="hand2",
            command=self._rotar_vista,
        )
        self.btn_rotar.grid(row=0, column=3, sticky="ew", padx=(3, 0))

        self.btn_escanear = tk.Button(
            col_visor,
            text="▶  ESCANEAR CABLE UTP",
            font=("Segoe UI", 10, "bold"),
            bg=ACCENT_BLUE,
            fg="white",
            activebackground="#0369a1",
            activeforeground="white",
            relief="flat",
            pady=9,
            cursor="hand2",
            state="disabled",
            command=self.iniciar_escaneo,
        )
        self.btn_escanear.pack(fill="x", padx=12, pady=(4, 8))

        # Control de umbral
        frame_umb = tk.Frame(
            col_visor, bg="#0a101d", highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        frame_umb.pack(fill="x", padx=12, pady=(0, 10))

        top_u = tk.Frame(frame_umb, bg="#0a101d")
        top_u.pack(fill="x", padx=8, pady=(4, 0))

        tk.Label(
            top_u,
            text="UMBRAL DE CONFIANZA:",
            font=("Segoe UI", 8, "bold"),
            bg="#0a101d",
            fg=TEXT_SECONDARY,
        ).pack(side="left")

        self.lbl_umbral_val = tk.Label(
            top_u,
            text="60.0%",
            font=("Consolas", 9, "bold"),
            bg="#0a101d",
            fg=ACCENT_CYAN,
        )
        self.lbl_umbral_val.pack(side="right")

        self.slider_umbral = tk.Scale(
            frame_umb,
            from_=40.0,
            to=95.0,
            resolution=1.0,
            orient="horizontal",
            variable=self.umbral_var,
            showvalue=False,
            bg="#0a101d",
            fg=TEXT_PRIMARY,
            troughcolor=BG_ELEVATED,
            activebackground=ACCENT_CYAN,
            highlightthickness=0,
            command=self._al_cambiar_umbral,
        )
        self.slider_umbral.pack(fill="x", padx=8, pady=(0, 6))

        # ---------------- COLUMNA 2 (CENTRO): ASISTENTE VIRTUAL JARVIS ----------------
        col_jarvis = tk.Frame(
            top_grid, bg=BG_CARD, highlightbackground=ACCENT_CYAN, highlightthickness=1
        )
        col_jarvis.grid(row=0, column=1, sticky="nsew", padx=6)

        hdr_j = tk.Frame(col_jarvis, bg=BG_CARD)
        hdr_j.pack(fill="x", padx=12, pady=(10, 2))

        tk.Label(
            hdr_j,
            text="2. ASISTENTE VIRTUAL J.A.R.V.I.S.",
            font=("Segoe UI", 10, "bold"),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
        ).pack(side="left")

        self.lbl_estado_jarvis = tk.Label(
            hdr_j,
            text="EN ESPERA",
            font=("Consolas", 8, "bold"),
            bg=BG_ELEVATED,
            fg=ACCENT_GOLD,
            padx=8,
            pady=2,
        )
        self.lbl_estado_jarvis.pack(side="right")

        # Núcleo animado tipo Jarvis
        self.canvas_jarvis = tk.Canvas(
            col_jarvis,
            width=360,
            height=135,
            bg="#070d19",
            highlightthickness=1,
            highlightbackground="#1e293b",
        )
        self.canvas_jarvis.pack(padx=12, pady=4)

        # Módulo de identificación de operador ("Ingrese su nombre")
        self.frame_nombre = tk.Frame(
            col_jarvis, bg="#0a1222", highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        self.frame_nombre.pack(fill="x", padx=12, pady=(4, 6))

        self.lbl_prompt_nombre = tk.Label(
            self.frame_nombre,
            text="IDENTIFICACIÓN DE OPERADOR • INGRESE SU NOMBRE:",
            font=("Segoe UI", 8, "bold"),
            bg="#0a1222",
            fg=ACCENT_GOLD,
        )
        self.lbl_prompt_nombre.pack(anchor="w", padx=8, pady=(6, 2))

        fila_input = tk.Frame(self.frame_nombre, bg="#0a1222")
        fila_input.pack(fill="x", padx=8, pady=(0, 8))

        self.entry_nombre = tk.Entry(
            fila_input,
            font=("Segoe UI", 10, "bold"),
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT_CYAN,
            relief="flat",
        )
        self.entry_nombre.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 6))
        self.entry_nombre.bind("<Return>", lambda e: self._registrar_nombre_usuario())

        self.btn_confirmar_nombre = tk.Button(
            fila_input,
            text="Confirmar",
            font=("Segoe UI", 9, "bold"),
            bg=ACCENT_CYAN,
            fg="#04070e",
            activebackground="#22d3ee",
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
            command=self._registrar_nombre_usuario,
        )
        self.btn_confirmar_nombre.pack(side="right")

        # Consola de diálogo y explicación detallada de Jarvis
        hdr_exp = tk.Frame(col_jarvis, bg=BG_CARD)
        hdr_exp.pack(fill="x", padx=12, pady=(2, 2))

        tk.Label(
            hdr_exp,
            text="INFORME EXPLICATIVO DE J.A.R.V.I.S.:",
            font=("Segoe UI", 8, "bold"),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
        ).pack(side="left")

        btn_repetir = tk.Button(
            hdr_exp,
            text="🔁 Repetir Voz",
            font=("Segoe UI", 8, "bold"),
            bg=BG_ELEVATED,
            fg=ACCENT_CYAN,
            relief="flat",
            padx=8,
            pady=1,
            cursor="hand2",
            command=lambda: self.voz.hablar(self.voz.ultimo_mensaje),
        )
        btn_repetir.pack(side="right")

        self.txt_jarvis = tk.Text(
            col_jarvis,
            height=9,
            bg="#080d18",
            fg=TEXT_PRIMARY,
            font=("Segoe UI", 9),
            wrap="word",
            relief="flat",
            padx=10,
            pady=8,
            highlightthickness=1,
            highlightbackground=BORDER_SUBTLE,
        )
        self.txt_jarvis.pack(fill="both", expand=True, padx=12, pady=(2, 10))
        self.txt_jarvis.tag_configure("jarvis_tag", foreground=ACCENT_CYAN, font=("Consolas", 9, "bold"))
        self.txt_jarvis.tag_configure("razon_tag", foreground="#e2e8f0", font=("Segoe UI", 9))
        self.txt_jarvis.tag_configure("lab_tag", foreground="#34d399", font=("Segoe UI", 9, "bold"))
        self.txt_jarvis.config(state="disabled")

        # ---------------- COLUMNA 3 (DERECHA): TELEMETRÍA Y SOFTMAX ----------------
        col_der = tk.Frame(top_grid, bg=BG_MAIN)
        col_der.grid(row=0, column=2, sticky="nsew", padx=(6, 0))

        # KPIs
        frame_kpis = tk.Frame(col_der, bg=BG_MAIN)
        frame_kpis.pack(fill="x", pady=(0, 8))
        frame_kpis.columnconfigure((0, 1, 2), weight=1)

        self.kpi_total = self._crear_tarjeta_kpi(frame_kpis, 0, "ESCANEO", "0", TEXT_PRIMARY)
        self.kpi_ok = self._crear_tarjeta_kpi(frame_kpis, 1, "ÓPTIMOS", "0", "#10b981")
        self.kpi_fail = self._crear_tarjeta_kpi(frame_kpis, 2, "CON FALLA", "0", "#ef4444")

        # Tarjeta Veredicto
        self.panel_veredicto = tk.Frame(
            col_der, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=2
        )
        self.panel_veredicto.pack(fill="x", pady=(0, 8))

        self.lbl_estado_titulo = tk.Label(
            self.panel_veredicto,
            text="VEREDICTO: EN ESPERA",
            font=("Segoe UI", 11, "bold"),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
            anchor="w",
            wraplength=360,
        )
        self.lbl_estado_titulo.pack(fill="x", padx=12, pady=(10, 2))

        self.lbl_confianza = tk.Label(
            self.panel_veredicto,
            text="CERTEZA DEL MODELO: --%",
            font=("Consolas", 11, "bold"),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
            anchor="w",
        )
        self.lbl_confianza.pack(fill="x", padx=12, pady=(0, 10))

        # Gráfica Softmax
        card_softmax = tk.Frame(
            col_der, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        card_softmax.pack(fill="both", expand=True)

        tk.Label(
            card_softmax,
            text="3. PROBABILIDADES SOFTMAX POR CLASE",
            font=("Segoe UI", 9, "bold"),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
        ).pack(anchor="w", padx=12, pady=(10, 4))

        self.canvas_barras = tk.Canvas(
            card_softmax,
            height=210,
            bg=BG_CARD,
            highlightthickness=0,
        )
        self.canvas_barras.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.canvas_barras.bind("<Configure>", lambda e: self._dibujar_barras_softmax())

        # ================= PANEL INFERIOR: BITÁCORA COMPLETA =================
        card_log = tk.Frame(
            self.root, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        card_log.pack(fill="x", padx=12, pady=(0, 10))

        hdr_log = tk.Frame(card_log, bg=BG_CARD)
        hdr_log.pack(fill="x", padx=12, pady=(6, 4))

        tk.Label(
            hdr_log,
            text="BITÁCORA DE AUDITORÍA DE LABORATORIO (CAPA 1)",
            font=("Segoe UI", 9, "bold"),
            bg=BG_CARD,
            fg=ACCENT_CYAN,
        ).pack(side="left")

        btn_exportar = tk.Button(
            hdr_log,
            text="⬇ Exportar Reporte CSV",
            font=("Segoe UI", 8, "bold"),
            bg=BG_ELEVATED,
            fg=TEXT_PRIMARY,
            activebackground="#334155",
            activeforeground="white",
            relief="flat",
            padx=10,
            pady=2,
            cursor="hand2",
            command=self.exportar_bitacora_csv,
        )
        btn_exportar.pack(side="right")

        tabla_wrap = tk.Frame(card_log, bg=BG_CARD)
        tabla_wrap.pack(fill="x", padx=12, pady=(0, 8))

        cols = ("hora", "operador", "archivo", "veredicto", "confianza", "ms")
        self.tree_log = ttk.Treeview(tabla_wrap, columns=cols, show="headings", height=4)
        self.tree_log.heading("hora", text="Hora")
        self.tree_log.heading("operador", text="Operador")
        self.tree_log.heading("archivo", text="Muestra Evaluada")
        self.tree_log.heading("veredicto", text="Diagnóstico")
        self.tree_log.heading("confianza", text="Confianza")
        self.tree_log.heading("ms", text="Latencia")

        self.tree_log.column("hora", width=80, anchor="center")
        self.tree_log.column("operador", width=140, anchor="w")
        self.tree_log.column("archivo", width=260, anchor="w")
        self.tree_log.column("veredicto", width=220, anchor="w")
        self.tree_log.column("confianza", width=100, anchor="center")
        self.tree_log.column("ms", width=100, anchor="center")

        scroll = ttk.Scrollbar(tabla_wrap, orient="vertical", command=self.tree_log.yview)
        self.tree_log.configure(yscrollcommand=scroll.set)
        self.tree_log.pack(side="left", fill="x", expand=True)
        scroll.pack(side="right", fill="y")

    # ---------------- LÓGICA DEL ASISTENTE JARVIS ----------------
    def _iniciar_protocolo_bienvenida(self):
        self.entry_nombre.focus_set()
        mensaje = (
            "Sistemas en línea. Soy J.A.R.V.I.S., asistente de diagnóstico de capa uno. "
            "Por favor, ingrese su nombre para iniciar la sesión."
        )
        self._escribir_consola_jarvis("J.A.R.V.I.S. // INICIO DE SESIÓN", mensaje, "")
        self.voz.hablar(mensaje)

    def _registrar_nombre_usuario(self):
        nombre = self.entry_nombre.get().strip()
        if not nombre:
            self.voz.hablar("Por favor, escriba su nombre antes de continuar.")
            self.entry_nombre.focus_set()
            return

        self.nombre_usuario = nombre
        self.lbl_prompt_nombre.config(
            text=f"OPERADOR ACTIVO: {self.nombre_usuario.upper()}", fg="#10b981"
        )
        self.btn_confirmar_nombre.config(text="Actualizar")

        saludo = (
            f"Bienvenido, {self.nombre_usuario}. Todos los protocolos neuronales están calibrados. "
            "Cuando esté listo, ingrese la imagen de su cable UTP o active la cámara en vivo."
        )
        self._escribir_consola_jarvis(
            f"J.A.R.V.I.S. // OPERADOR {self.nombre_usuario.upper()}",
            saludo,
            "Esperando muestra en el visor óptico (Botón 'Imagen' o 'Cámara').",
        )
        self.voz.hablar(saludo)

    def _cambiar_timbre_voz(self):
        etiqueta = self.voz.alternar_perfil()
        self.btn_perfil_voz.config(text=f"🎙️ TIMBRE: {etiqueta}")
        if self.voz.ultimo_mensaje:
            self.voz.hablar(self.voz.ultimo_mensaje)

    def _escribir_consola_jarvis(self, encabezado, cuerpo, recomendacion):
        self.txt_jarvis.config(state="normal")
        self.txt_jarvis.delete("1.0", tk.END)
        self.txt_jarvis.insert(tk.END, f"{encabezado}\n\n", "jarvis_tag")
        self.txt_jarvis.insert(tk.END, f"{cuerpo}\n\n", "razon_tag")
        if recomendacion:
            self.txt_jarvis.insert(tk.END, f"{recomendacion}", "lab_tag")
        self.txt_jarvis.config(state="disabled")

    def _actualizar_estado_voz(self, hablando):
        self.jarvis_hablando = hablando
        self.root.after(
            0,
            lambda: self.lbl_estado_jarvis.config(
                text="TRANSMITIENDO VOZ..." if hablando else "EN LÍNEA",
                fg=ACCENT_CYAN if hablando else "#10b981",
            ),
        )

    def _alternar_voz(self):
        self.voz.activa = not self.voz.activa
        if self.voz.activa:
            self.btn_voz.config(text="🔊 VOZ: ACTIVA", fg=ACCENT_CYAN)
        else:
            self.voz.detener()
            self.btn_voz.config(text="🔇 VOZ: SILENCIO", fg=TEXT_MUTED)

    def _animar_nucleo_jarvis(self):
        self.canvas_jarvis.delete("all")
        w = self.canvas_jarvis.winfo_width()
        if w < 50:
            w = 360
        cx, cy = w // 2, 67

        self.angulo_core = (self.angulo_core + (8 if self.jarvis_hablando else 3)) % 360
        pulso = 4 * math.sin(math.radians(self.angulo_core * 2)) if self.jarvis_hablando else 0

        r_ext = 48 + pulso
        color_ring = ACCENT_GOLD if self.escaneando else ACCENT_CYAN
        self.canvas_jarvis.create_arc(
            cx - r_ext, cy - r_ext, cx + r_ext, cy + r_ext,
            start=self.angulo_core, extent=110, style="arc", outline=color_ring, width=2
        )
        self.canvas_jarvis.create_arc(
            cx - r_ext, cy - r_ext, cx + r_ext, cy + r_ext,
            start=self.angulo_core + 180, extent=110, style="arc", outline=color_ring, width=2
        )

        r_med = 35
        self.canvas_jarvis.create_arc(
            cx - r_med, cy - r_med, cx + r_med, cy + r_med,
            start=-self.angulo_core * 1.5, extent=140, style="arc", outline="#38bdf8", width=2
        )
        self.canvas_jarvis.create_arc(
            cx - r_med, cy - r_med, cx + r_med, cy + r_med,
            start=-self.angulo_core * 1.5 + 180, extent=140, style="arc", outline="#38bdf8", width=2
        )

        r_int = 18 + (pulso * 0.8)
        self.canvas_jarvis.create_oval(
            cx - r_int, cy - r_int, cx + r_int, cy + r_int,
            fill="#083344", outline=color_ring, width=2
        )
        self.canvas_jarvis.create_text(
            cx, cy, text="AI", fill=TEXT_PRIMARY, font=("Consolas", 10, "bold")
        )

        for lado in (-1, 1):
            for i in range(5):
                bx = cx + lado * (68 + i * 11)
                amp = (
                    abs(math.sin(math.radians(self.angulo_core * 3 + i * 45))) * 24 + 4
                    if (self.jarvis_hablando or self.escaneando)
                    else 4
                )
                self.canvas_jarvis.create_line(
                    bx, cy - amp, bx, cy + amp, fill=color_ring, width=3
                )

        self.root.after(40, self._animar_nucleo_jarvis)

    # ---------------- COMPONENTES DE INTERFAZ ----------------
    def _crear_tarjeta_kpi(self, parent, col_idx, titulo, valor_inicial, color_val):
        card = tk.Frame(
            parent, bg=BG_CARD, highlightbackground=BORDER_SUBTLE, highlightthickness=1
        )
        pad_l = 0 if col_idx == 0 else 4
        pad_r = 0 if col_idx == 2 else 4
        card.grid(row=0, column=col_idx, sticky="ew", padx=(pad_l, pad_r))

        tk.Label(
            card,
            text=titulo,
            font=("Segoe UI", 8, "bold"),
            bg=BG_CARD,
            fg=TEXT_SECONDARY,
        ).pack(pady=(5, 0))

        lbl_val = tk.Label(
            card,
            text=valor_inicial,
            font=("Consolas", 13, "bold"),
            bg=BG_CARD,
            fg=color_val,
        )
        lbl_val.pack(pady=(0, 5))
        return lbl_val

    def _dibujar_hud_base(self, mensaje=None):
        self.canvas.delete("hud")
        w, h = 370, 245
        m = 10
        largo = 20
        coords = [
            (m, m + largo, m, m, m + largo, m),
            (w - m - largo, m, w - m, m, w - m, m + largo),
            (m, h - m - largo, m, h - m, m + largo, h - m),
            (w - m - largo, h - m, w - m, h - m, w - m, h - m - largo),
        ]
        for x1, y1, x2, y2, x3, y3 in coords:
            self.canvas.create_line(x1, y1, x2, y2, x3, y3, fill=ACCENT_CYAN, width=2, tags="hud")

        if mensaje:
            self.canvas.create_text(
                w // 2, h // 2, text=mensaje, fill=TEXT_MUTED,
                font=("Segoe UI", 9), justify="center", tags="hud"
            )

    def _cargar_modelo_tm(self):
        ruta_h5 = os.path.join(CARPETA_BASE, "keras_model.h5")
        posibles_tflite = ["model_unquant.tflite", "model.tflite"]
        ruta_tflite = next(
            (
                os.path.join(CARPETA_BASE, m)
                for m in posibles_tflite
                if os.path.exists(os.path.join(CARPETA_BASE, m))
            ),
            None,
        )

        if not os.path.exists(RUTA_ETIQUETAS) or (
            not os.path.exists(ruta_h5) and not ruta_tflite
        ):
            self.badge_modelo.config(text="● FALTA MODELO", fg="#f59e0b")
            return

        with open(RUTA_ETIQUETAS, "r", encoding="utf-8") as f:
            self.etiquetas = [
                linea.strip().split(" ", 1)[-1]
                for linea in f
                if linea.strip()
            ]

        try:
            if os.path.exists(ruta_h5):
                import tf_keras
                self.modelo_keras = tf_keras.models.load_model(ruta_h5, compile=False)
                self.tipo_modelo = "KERAS (.H5)"
            else:
                try:
                    from ai_edge_litert.interpreter import Interpreter  # type: ignore
                except ImportError:
                    import tensorflow as tf
                    Interpreter = tf.lite.Interpreter

                self.interprete_tflite = Interpreter(model_path=ruta_tflite)
                self.interprete_tflite.allocate_tensors()
                self.tipo_modelo = "TFLITE"

            self.badge_modelo.config(
                text=f"● {self.tipo_modelo} ACTIVO", fg="#10b981"
            )
            self._dibujar_barras_softmax()
        except Exception as error:
            self.badge_modelo.config(text="● ERROR MODELO", fg="#ef4444")
            self._escribir_consola_jarvis("ERROR DE SISTEMA", str(error), "")

    def _al_cambiar_umbral(self, _val):
        val = self.umbral_var.get()
        self.lbl_umbral_val.config(text=f"{val:.1f}%")
        self._dibujar_barras_softmax()

    def _dibujar_barras_softmax(self):
        self.canvas_barras.delete("all")
        w = self.canvas_barras.winfo_width()
        h = self.canvas_barras.winfo_height()
        if w < 50:
            w = 360
        if h < 50:
            h = 200

        etiquetas_mostrar = self.etiquetas if self.etiquetas else [
            "Buen Estado", "Mal Estado", "No es un cable UTP", "Incompleto"
        ]
        scores = (
            self.ultimas_predicciones
            if self.ultimas_predicciones is not None
            else [0.0] * len(etiquetas_mostrar)
        )

        colores_clase = {
            "buen_estado": "#10b981",
            "danado_defectuoso": "#ef4444",
            "incompleto": "#f59e0b",
            "cable_desconocido": "#64748b",
        }

        x_inicio = 125
        x_fin = w - 52
        ancho_barra = max(60, x_fin - x_inicio)
        espacio_fila = max(36, (h - 16) // max(1, len(etiquetas_mostrar)))

        for idx, nombre in enumerate(etiquetas_mostrar):
            y = 10 + idx * espacio_fila
            prob = float(scores[idx]) * 100.0 if idx < len(scores) else 0.0
            clave = ALIAS_CLASES.get(
                nombre.strip().lower().replace(" ", "_").replace("ñ", "n"),
                "cable_desconocido",
            )
            color_bar = colores_clase.get(clave, ACCENT_CYAN)

            self.canvas_barras.create_text(
                2, y + 10, text=nombre[:18], anchor="w",
                fill=TEXT_PRIMARY, font=("Segoe UI", 9, "bold")
            )

            self.canvas_barras.create_rectangle(
                x_inicio, y + 2, x_inicio + ancho_barra, y + 18,
                fill="#060911", outline=BORDER_SUBTLE
            )

            largo_fill = int((prob / 100.0) * ancho_barra)
            if largo_fill > 0:
                self.canvas_barras.create_rectangle(
                    x_inicio, y + 2, x_inicio + largo_fill, y + 18,
                    fill=color_bar, outline=""
                )

            self.canvas_barras.create_text(
                x_inicio + ancho_barra + 6, y + 10,
                text=f"{prob:5.1f}%", anchor="w",
                fill=TEXT_PRIMARY if prob >= self.umbral_var.get() else TEXT_SECONDARY,
                font=("Consolas", 9, "bold")
            )

        x_umbral = x_inicio + int((self.umbral_var.get() / 100.0) * ancho_barra)
        self.canvas_barras.create_line(
            x_umbral, 4, x_umbral, 10 + len(etiquetas_mostrar) * espacio_fila - 10,
            fill=ACCENT_CYAN, width=2, dash=(4, 3)
        )

    # ---------------- VISOR Y CÁMARA OPTIMIZADA ----------------
    def _rotar_vista(self):
        self.rotacion_camara = (self.rotacion_camara + 90) % 360
        self._id_img_visor = None
        if not self.camara_activa and self.imagen_pil_actual is not None:
            self.imagen_pil_actual = self.imagen_pil_actual.rotate(-90, expand=True)
            self._mostrar_pil_en_visor(self.imagen_pil_actual, es_video=False)

    def _mostrar_pil_en_visor(self, img_pil, es_video=False):
        if es_video:
            self.imagen_tk = ImageTk.PhotoImage(img_pil)
            if self._id_img_visor is None:
                self.canvas.delete("all")
                self._id_img_visor = self.canvas.create_image(185, 122, image=self.imagen_tk)
                self._dibujar_hud_base()
            else:
                self.canvas.itemconfig(self._id_img_visor, image=self.imagen_tk)
            return

        self._id_img_visor = None
        vista = img_pil.copy()
        vista.thumbnail((348, 224), Image.Resampling.LANCZOS)
        self.imagen_tk = ImageTk.PhotoImage(vista)
        self.canvas.delete("all")
        self.canvas.create_image(185, 122, image=self.imagen_tk)
        self._dibujar_hud_base()

    def cargar_imagen(self):
        if self.camara_activa:
            self._detener_camara()

        ruta = filedialog.askopenfilename(
            title="Seleccionar imagen del cable UTP",
            filetypes=[("Imágenes", "*.jpg *.jpeg *.png *.webp *.bmp")],
        )
        if not ruta:
            return

        self.ruta_imagen = ruta
        self.imagen_pil_actual = Image.open(ruta).convert("RGB")
        self._mostrar_pil_en_visor(self.imagen_pil_actual, es_video=False)

        if self.tipo_modelo is not None:
            self.btn_escanear.config(state="normal", text="▶  ESCANEAR CABLE UTP")
            self.panel_veredicto.config(bg=BG_CARD, highlightbackground=BORDER_SUBTLE)
            self.lbl_estado_titulo.config(text="MUESTRA CARGADA", bg=BG_CARD, fg=ACCENT_CYAN)
            self.lbl_confianza.config(text="LISTO PARA ESCANEO", bg=BG_CARD, fg=TEXT_SECONDARY)

            op = self.nombre_usuario if self.nombre_usuario else "Operador"
            aviso = (
                f"Muestra cargada en el visor, {op}. "
                "Presione Escanear Cable UTP cuando desee iniciar el análisis."
            )
            self._escribir_consola_jarvis(
                "J.A.R.V.I.S. // MUESTRA DETECTADA",
                aviso,
                f"Archivo: {os.path.basename(ruta)}",
            )
            self.voz.hablar(aviso)

    def alternar_camara(self):
        if self._camara_conectando:
            return

        if self.camara_activa:
            self._detener_camara()
            return

        if not OPENCV_DISPONIBLE:
            messagebox.showwarning("OpenCV no disponible", "No se detectó OpenCV (cv2) en este entorno.")
            return

        self._camara_conectando = True
        self.btn_camara.config(text="⏳ Buscando...", state="disabled")
        self.canvas.delete("all")
        self._id_img_visor = None
        self._dibujar_hud_base("Conectando cámara del celular...\nMantenga Iriun Webcam abierto")

        threading.Thread(target=self._conectar_camara_worker, daemon=True).start()

    def _conectar_camara_worker(self):
        cam_encontrada = None
        # CAP_MSMF decodifica correctamente los colores NV12/I420 de cámaras virtuales en Windows
        backends = [cv2.CAP_MSMF, cv2.CAP_DSHOW, cv2.CAP_ANY] if os.name == "nt" else [cv2.CAP_ANY]

        for backend in backends:
            for indice in (0, 1, 2, 3):
                cam_prueba = None
                try:
                    cam_prueba = cv2.VideoCapture(indice, backend)
                    if cam_prueba is not None and cam_prueba.isOpened():
                        cam_prueba.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                        cam_prueba.set(cv2.CAP_PROP_CONVERT_RGB, 1)
                        if backend == cv2.CAP_DSHOW:
                            cam_prueba.set(
                                cv2.CAP_PROP_FOURCC,
                                cv2.VideoWriter_fourcc(*"MJPG"),
                            )

                        # Leer cuadros iniciales para estabilizar el flujo de video
                        for _ in range(4):
                            ret, frame = cam_prueba.read()
                            if (
                                ret
                                and frame is not None
                                and frame.ndim == 3
                                and frame.shape[2] == 3
                                and frame.size > 0
                            ):
                                cam_encontrada = cam_prueba
                                break
                            time.sleep(0.06)

                        if cam_encontrada is not None:
                            break
                    if cam_prueba is not None:
                        cam_prueba.release()
                except Exception:
                    if cam_prueba is not None:
                        try:
                            cam_prueba.release()
                        except Exception:
                            pass
            if cam_encontrada is not None:
                break

        if cam_encontrada is not None:
            self.root.after(0, self._al_conectar_camara, cam_encontrada)
        else:
            self.root.after(0, self._al_fallar_camara)

    def _al_conectar_camara(self, cam):
        self._camara_conectando = False
        self.cap = cam
        self.camara_activa = True
        self._nuevo_frame = False
        self._frame_vista_pil = None
        self._id_img_visor = None

        self.ruta_imagen = "Captura_Camara_Vivo.jpg"
        self.btn_camara.config(text="⏹ Cerrar", bg="#dc2626", fg="white", state="normal")
        if self.tipo_modelo is not None:
            self.btn_escanear.config(state="normal", text="📸  CAPTURAR Y DIAGNOSTICAR")

        op = self.nombre_usuario if self.nombre_usuario else "Operador"
        self.voz.hablar(
            f"Enlace de video establecido, {op}. Enfoque el cable UTP y presione Capturar y Diagnosticar."
        )

        threading.Thread(target=self._bucle_lectura_camara, daemon=True).start()
        self._actualizar_frame_camara()

    def _al_fallar_camara(self):
        self._camara_conectando = False
        self.btn_camara.config(text="📷 Cámara", bg=BG_ELEVATED, fg=ACCENT_CYAN, state="normal")
        self._dibujar_hud_base("No se detectó cámara activa.\nAbra Iriun Webcam en PC y celular.")
        messagebox.showwarning(
            "Sin cámara detectada",
            "No se pudo abrir la cámara.\n\n"
            "1. Abre Iriun Webcam en tu celular y en Windows.\n"
            "2. Verifica que el video del celular se vea en la ventana de Iriun.\n"
            "3. Asegúrate de que ninguna otra app esté usando la cámara."
        )

    def _bucle_lectura_camara(self):
        while self.camara_activa:
            with self._lock_camara:
                if not self.camara_activa or self.cap is None:
                    break
                ret, frame = self.cap.read()

            if not ret or frame is None or frame.ndim != 3:
                time.sleep(0.02)
                continue

            if self.rotacion_camara == 90:
                frame = cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
            elif self.rotacion_camara == 180:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            elif self.rotacion_camara == 270:
                frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)

            rgb_completo = np.ascontiguousarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            h, w, _ = rgb_completo.shape
            escala = min(348 / max(1, w), 224 / max(1, h))
            nuevo_w, nuevo_h = max(1, int(w * escala)), max(1, int(h * escala))
            rgb_mini = np.ascontiguousarray(
                cv2.resize(rgb_completo, (nuevo_w, nuevo_h), interpolation=cv2.INTER_LINEAR)
            )

            self.frame_camara_rgb = Image.fromarray(rgb_completo)
            self._frame_vista_pil = Image.fromarray(rgb_mini)
            self._nuevo_frame = True
            time.sleep(0.03)

    def _actualizar_frame_camara(self):
        if not self.camara_activa:
            return
        if self._nuevo_frame and not self.escaneando and self._frame_vista_pil is not None:
            self._nuevo_frame = False
            self._mostrar_pil_en_visor(self._frame_vista_pil, es_video=True)
        self.root.after(35, self._actualizar_frame_camara)

    def _detener_camara(self):
        self.camara_activa = False
        self._id_img_visor = None
        with self._lock_camara:
            if self.cap is not None:
                self.cap.release()
                self.cap = None

        self.btn_camara.config(text="📷 Cámara", bg=BG_ELEVATED, fg=ACCENT_CYAN, state="normal")
        self.btn_escanear.config(text="▶  ESCANEAR CABLE UTP")

    # ---------------- INFERENCIA NEURONAL Y DIAGNÓSTICO ----------------
    def iniciar_escaneo(self):
        if self.tipo_modelo is None:
            return

        if self.camara_activa and self.frame_camara_rgb is not None:
            self.imagen_pil_actual = self.frame_camara_rgb.copy()
            self._mostrar_pil_en_visor(self.imagen_pil_actual, es_video=False)

        if self.imagen_pil_actual is None:
            return

        self.escaneando = True
        self.pos_linea = 14
        self.btn_cargar.config(state="disabled")
        self.btn_lote.config(state="disabled")
        self.btn_escanear.config(state="disabled")

        self.panel_veredicto.config(bg=BG_CARD, highlightbackground=ACCENT_CYAN)
        self.lbl_estado_titulo.config(text="ANALIZANDO CABLEADO...", bg=BG_CARD, fg=ACCENT_CYAN)
        self.lbl_confianza.config(text="PROCESANDO CAPAS CNN", bg=BG_CARD, fg=ACCENT_GOLD)

        self._animar_escaner()
        nombre_muestra = os.path.basename(self.ruta_imagen) if self.ruta_imagen else "Muestra"
        threading.Thread(
            target=self._ejecutar_inferencia,
            args=(self.imagen_pil_actual.copy(), nombre_muestra, True),
            daemon=True,
        ).start()

    def _animar_escaner(self):
        if not self.escaneando:
            self.canvas.delete("laser")
            return

        self.canvas.delete("laser")
        self.canvas.create_rectangle(
            14, self.pos_linea - 5, 356, self.pos_linea + 5,
            fill="#083344", outline="", stipple="gray50", tags="laser"
        )
        self.canvas.create_line(
            14, self.pos_linea, 356, self.pos_linea,
            fill="#22d3ee", width=3, tags="laser"
        )

        self.pos_linea += self.direccion_linea
        if self.pos_linea >= 230 or self.pos_linea <= 14:
            self.direccion_linea *= -1

        self.root.after(22, self._animar_escaner)

    def _ejecutar_inferencia(self, img_pil, nombre_muestra, con_retardo_visual):
        try:
            t0 = time.perf_counter()
            img_224 = ImageOps.fit(img_pil, (224, 224), Image.Resampling.LANCZOS)
            matriz_cruda = np.asarray(img_224)

            if self.tipo_modelo.startswith("KERAS"):
                entrada = np.expand_dims(
                    (matriz_cruda.astype(np.float32) / 127.5) - 1.0, axis=0
                )
                predicciones = self.modelo_keras.predict(entrada, verbose=0)[0]
            else:
                entrada_info = self.interprete_tflite.get_input_details()[0]
                salida_info = self.interprete_tflite.get_output_details()[0]
                matriz = np.expand_dims(matriz_cruda, axis=0)
                matriz = (
                    (matriz.astype(np.float32) / 127.5) - 1.0
                    if entrada_info["dtype"] == np.float32
                    else matriz.astype(np.uint8)
                )
                self.interprete_tflite.set_tensor(entrada_info["index"], matriz)
                self.interprete_tflite.invoke()
                predicciones = self.interprete_tflite.get_tensor(salida_info["index"])[0]

            latencia_ms = round((time.perf_counter() - t0) * 1000, 1)
            demora = 750 if con_retardo_visual else 50
            self.root.after(
                demora,
                self._procesar_resultado,
                predicciones,
                nombre_muestra,
                latencia_ms,
                con_retardo_visual,
            )
        except Exception as error:
            self.root.after(0, self._mostrar_error, str(error))

    def _procesar_resultado(self, predicciones, nombre_muestra, latencia_ms, hablar_resultado=True):
        self.escaneando = False
        self.btn_cargar.config(state="normal")
        self.btn_lote.config(state="normal")
        self.btn_escanear.config(state="normal")

        self.ultimas_predicciones = predicciones
        self.lbl_latencia.config(text=f"LATENCIA: {latencia_ms} ms")

        indices_ord = np.argsort(predicciones)[::-1]
        idx_1 = int(indices_ord[0])
        idx_2 = int(indices_ord[1]) if len(indices_ord) > 1 else idx_1

        clase_1 = self.etiquetas[idx_1]
        conf_1 = round(float(predicciones[idx_1]) * 100, 1)
        clase_2 = self.etiquetas[idx_2]
        conf_2 = round(float(predicciones[idx_2]) * 100, 1)

        clave_limpia = clase_1.strip().lower().replace(" ", "_").replace("ñ", "n")
        clave_final = ALIAS_CLASES.get(clave_limpia, clave_limpia)
        umbral_actual = self.umbral_var.get()

        bajo_umbral = False
        if conf_1 < umbral_actual:
            clave_final = "cable_desconocido"
            bajo_umbral = True

        info = VEREDICTOS.get(
            clave_final,
            {
                "titulo": clase_1.upper(),
                "corto": clase_1,
                "color": ACCENT_CYAN,
                "bg_tint": BG_ELEVATED,
                "razon_tecnica": "Clasificación completada por la red convolucional.",
                "uso_laboratorio": "Verifique el enlace antes de operar.",
            },
        )

        self.panel_veredicto.config(bg=info["bg_tint"], highlightbackground=info["color"])
        self.lbl_estado_titulo.config(text=info["titulo"], bg=info["bg_tint"], fg="white")
        self.lbl_confianza.config(
            text=f"CONFIANZA: {conf_1}% (2da: {clase_2} {conf_2}%)",
            bg=info["bg_tint"],
            fg="#f1f5f9",
        )

        op = self.nombre_usuario if self.nombre_usuario else "Operador"
        if bajo_umbral:
            explicacion_escrita = (
                f"Operador {op}, la probabilidad máxima fue {conf_1}% ({clase_1}), "
                f"lo cual no supera el umbral de seguridad de {umbral_actual:.0f}%. "
                f"{info['razon_tecnica']}"
            )
            guion_voz = (
                f"Atención, {op}. El nivel de confianza fue de {conf_1} por ciento, por debajo del umbral de seguridad. "
                "La muestra no corresponde a un cable UTP reconocible o requiere mejor iluminación."
            )
        else:
            explicacion_escrita = (
                f"Diagnóstico para {op}: Se seleccionó '{info['corto']}' con {conf_1}% de certeza "
                f"(superando por {round(conf_1 - conf_2, 1)}% a '{clase_2}').\n\n"
                f"POR QUÉ SE ELIGIÓ ESTA OPCIÓN: {info['razon_tecnica']}"
            )
            if clave_final == "buen_estado":
                guion_voz = (
                    f"Diagnóstico completado, {op}. El cable UTP se encuentra completo y en buen estado, "
                    f"con una certeza del {conf_1} por ciento. Se confirmó recubrimiento íntegro y conector RJ45 "
                    "correctamente ponchado. Está listo para usarse en su trabajo de laboratorio."
                )
            elif clave_final == "danado_defectuoso":
                guion_voz = (
                    f"Alerta técnica, {op}. El cable está dañado o en mal estado, con {conf_1} por ciento de certeza. "
                    "Los filtros detectaron cortes en el aislamiento o cobre expuesto, lo que causará fallos en capa uno. "
                    "No debe utilizarse en el laboratorio."
                )
            elif clave_final == "incompleto":
                guion_voz = (
                    f"Escaneo finalizado, {op}. El cable está incompleto, con una confianza del {conf_1} por ciento. "
                    "Se identificaron los pares trenzados expuestos porque aún le falta el ponchado del conector RJ45. "
                    "Debe crimpar el conector bajo norma TIA 568 antes de conectarlo."
                )
            else:
                guion_voz = (
                    f"Atención, {op}. La muestra evaluada simplemente no es un cable UTP, "
                    f"con una certeza del {conf_1} por ciento. Por favor, ingrese la imagen de un cable de red."
                )

        self._escribir_consola_jarvis(
            f"J.A.R.V.I.S. // ANÁLISIS DE {nombre_muestra.upper()}",
            explicacion_escrita,
            info["uso_laboratorio"],
        )

        self._dibujar_barras_softmax()
        self._registrar_en_bitacora(nombre_muestra, clave_final, info["corto"], conf_1, latencia_ms)

        if hablar_resultado:
            self.voz.hablar(guion_voz)

    def _registrar_en_bitacora(self, archivo, clave_final, veredicto_corto, confianza, latencia_ms):
        self.total_escaneados += 1
        if clave_final == "buen_estado":
            self.total_aprobados += 1
        elif clave_final in ("danado_defectuoso", "incompleto"):
            self.total_alertas += 1

        self.kpi_total.config(text=str(self.total_escaneados))
        self.kpi_ok.config(text=str(self.total_aprobados))
        self.kpi_fail.config(text=str(self.total_alertas))

        hora = datetime.now().strftime("%H:%M:%S")
        op = self.nombre_usuario if self.nombre_usuario else "Sin registrar"
        fila = (hora, op, archivo, veredicto_corto, f"{confianza}%", f"{latencia_ms} ms")
        self.historial_registros.append(fila)
        self.tree_log.insert("", 0, values=fila)

    def escanear_carpeta_lote(self):
        if self.tipo_modelo is None:
            return
        if self.camara_activa:
            self._detener_camara()

        carpeta = filedialog.askdirectory(title="Seleccionar carpeta de muestras")
        if not carpeta:
            return

        exts = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
        archivos = [
            os.path.join(carpeta, f)
            for f in sorted(os.listdir(carpeta))
            if f.lower().endswith(exts)
        ]
        if not archivos:
            messagebox.showinfo("Carpeta vacía", "No hay imágenes válidas en esa carpeta.")
            return

        self.btn_cargar.config(state="disabled")
        self.btn_lote.config(state="disabled")
        self.btn_escanear.config(state="disabled")

        op = self.nombre_usuario if self.nombre_usuario else "Operador"
        self.voz.hablar(f"Iniciando inspección por lote de {len(archivos)} muestras, {op}.")

        def _procesar_lote():
            for idx, ruta in enumerate(archivos):
                img_pil = Image.open(ruta).convert("RGB")
                self.root.after(0, self._mostrar_pil_en_visor, img_pil, False)
                t0 = time.perf_counter()
                img_224 = ImageOps.fit(img_pil, (224, 224), Image.Resampling.LANCZOS)
                matriz_cruda = np.asarray(img_224)

                if self.tipo_modelo.startswith("KERAS"):
                    entrada = np.expand_dims((matriz_cruda.astype(np.float32) / 127.5) - 1.0, axis=0)
                    preds = self.modelo_keras.predict(entrada, verbose=0)[0]
                else:
                    entrada_info = self.interprete_tflite.get_input_details()[0]
                    salida_info = self.interprete_tflite.get_output_details()[0]
                    matriz = np.expand_dims(matriz_cruda, axis=0)
                    matriz = (
                        (matriz.astype(np.float32) / 127.5) - 1.0
                        if entrada_info["dtype"] == np.float32
                        else matriz.astype(np.uint8)
                    )
                    self.interprete_tflite.set_tensor(entrada_info["index"], matriz)
                    self.interprete_tflite.invoke()
                    preds = self.interprete_tflite.get_tensor(salida_info["index"])[0]

                ms = round((time.perf_counter() - t0) * 1000, 1)
                es_ultima = idx == len(archivos) - 1
                self.root.after(0, self._procesar_resultado, preds, os.path.basename(ruta), ms, es_ultima)
                time.sleep(0.35)

            self.root.after(
                0,
                lambda: self.voz.hablar(
                    f"Inspección por lote finalizada, {op}. Se evaluaron {len(archivos)} muestras."
                ),
            )

        threading.Thread(target=_procesar_lote, daemon=True).start()

    def exportar_bitacora_csv(self):
        if not self.historial_registros:
            messagebox.showinfo("Sin datos", "Aún no hay inspecciones registradas.")
            return

        ruta_csv = filedialog.asksaveasfilename(
            title="Guardar bitácora CSV",
            defaultextension=".csv",
            initialfile=f"Bitacora_Jarvis_UTP_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
            filetypes=[("Archivo CSV (Excel)", "*.csv")],
        )
        if not ruta_csv:
            return

        with open(ruta_csv, mode="w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Hora", "Operador", "Muestra", "Diagnóstico", "Confianza", "Latencia"])
            writer.writerows(self.historial_registros)

        op = self.nombre_usuario if self.nombre_usuario else "Operador"
        self.voz.hablar(f"Reporte exportado correctamente a CSV, {op}.")
        messagebox.showinfo("Exportación exitosa", f"Bitácora guardada en:\n{ruta_csv}")

    def _mostrar_error(self, mensaje):
        self.escaneando = False
        self.btn_cargar.config(state="normal")
        self.btn_lote.config(state="normal")
        self.btn_escanear.config(state="normal")
        messagebox.showerror("Error en diagnóstico", mensaje)

    def _al_cerrar(self):
        self.voz.detener()
        self._detener_camara()
        self.root.destroy()


if __name__ == "__main__":
    ventana = tk.Tk()
    app = NetGuardJarvisApp(ventana)
    ventana.mainloop()