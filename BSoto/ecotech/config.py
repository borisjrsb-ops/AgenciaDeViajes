"""
Configuración centralizada.

Los secretos (API keys) NUNCA se escriben en el código: se leen desde
variables de entorno o desde un archivo .env local que está excluido
del control de versiones (.gitignore) y de la entrega pública.
"""
import logging
import os
from pathlib import Path

# Rutas del proyecto (relativas a la carpeta raíz, no rutas absolutas del equipo)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
ARCHIVO_USUARIOS = DATA_DIR / "usuarios.json"
ARCHIVO_HISTORIAL = DATA_DIR / "historial_consultas.json"
ARCHIVO_LOG = LOG_DIR / "ecotech.log"


def _cargar_archivo_env(ruta: Path = BASE_DIR / ".env") -> None:
    """Carga un .env simple (CLAVE=valor) sin depender de librerías externas.

    No sobrescribe variables que ya existan en el entorno del sistema,
    así el entorno real siempre tiene prioridad sobre el archivo.
    """
    if not ruta.is_file():
        return
    try:
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            os.environ.setdefault(clave.strip(), valor.strip().strip('"').strip("'"))
    except OSError:
        # Si el .env no se puede leer, se sigue con el entorno del sistema.
        pass


_cargar_archivo_env()


def _bool_env(nombre: str, defecto: bool = False) -> bool:
    return os.getenv(nombre, str(defecto)).strip().lower() in {"1", "true", "si", "sí", "yes"}


def _int_env(nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    try:
        valor = int(os.getenv(nombre, defecto))
    except ValueError:
        return defecto
    return max(minimo, min(maximo, valor))


# --- Parámetros de ejecución -------------------------------------------------
MODO_MOCK = _bool_env("ECOTECH_MODO_MOCK", False)          # fuerza datos simulados
TIMEOUT_SEGUNDOS = _int_env("ECOTECH_TIMEOUT", 8, 2, 30)    # timeout de cada request
MONEDA_BASE = "CLP"                                         # sueldos se definen en CLP
MAX_INTENTOS_LOGIN = 3
MINUTOS_BLOQUEO = 5
MINUTOS_SESION = 15                                         # expiración por inactividad
MAX_REGISTROS_HISTORIAL = 500


def obtener_api_key_cambio() -> str | None:
    """Devuelve la API key de ExchangeRate-API si está configurada.

    Se expone como función (y no como constante global) para que la key
    no quede impresa por accidente al inspeccionar el módulo o en logs.
    """
    clave = os.getenv("EXCHANGE_API_KEY", "").strip()
    return clave or None


def configurar_logging() -> None:
    """Log técnico a archivo (para el desarrollador), nunca a la pantalla.

    El usuario solo ve mensajes limpios; los detalles técnicos quedan aquí.
    Nunca se registran contraseñas, API keys ni URLs completas.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=ARCHIVO_LOG,
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        encoding="utf-8",
    )
