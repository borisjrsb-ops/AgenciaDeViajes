"""
Persistencia local segura en archivos JSON.

- Escritura atómica: se escribe a un archivo temporal y luego se reemplaza,
  así un corte a mitad de escritura no corrompe los datos.
- Permisos restrictivos (0600) en sistemas tipo Unix.
- Si un archivo está corrupto, se respalda y se continúa (no se cae el programa).
"""
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config
from .errores import PersistenciaError

log = logging.getLogger(__name__)


def leer_json(ruta: Path, defecto: Any) -> Any:
    if not ruta.exists():
        return defecto
    try:
        with ruta.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        respaldo = ruta.with_name(f"{ruta.stem}.corrupto-{datetime.now():%Y%m%d%H%M%S}{ruta.suffix}")
        log.error("Archivo JSON corrupto: %s. Respaldado como %s", ruta.name, respaldo.name)
        try:
            ruta.replace(respaldo)
        except OSError:
            pass
        return defecto
    except OSError as e:
        log.error("No se pudo leer %s: %s", ruta.name, type(e).__name__)
        raise PersistenciaError("No se pudieron leer los datos locales.") from None


def escribir_json(ruta: Path, datos: Any) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=".tmp_", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ruta)
        try:
            os.chmod(ruta, 0o600)  # solo el dueño puede leer/escribir (sin efecto real en Windows)
        except OSError:
            pass
    except OSError as e:
        log.error("No se pudo escribir %s: %s", ruta.name, type(e).__name__)
        raise PersistenciaError("No se pudieron guardar los datos locales.") from None


class HistorialConsultas:
    """Guarda cada consulta (clima / pago) con usuario, fecha y fuente de los datos."""

    def __init__(self, ruta: Path = config.ARCHIVO_HISTORIAL):
        self.ruta = ruta

    def agregar(self, tipo: str, usuario: str, datos: dict) -> None:
        historial = leer_json(self.ruta, [])
        if not isinstance(historial, list):
            historial = []
        historial.append({
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "tipo": tipo,
            "usuario": usuario,
            "datos": datos,
        })
        # Se limita el tamaño para que el archivo no crezca sin control
        escribir_json(self.ruta, historial[-config.MAX_REGISTROS_HISTORIAL:])

    def ultimos(self, cantidad: int = 10) -> list[dict]:
        historial = leer_json(self.ruta, [])
        return historial[-cantidad:] if isinstance(historial, list) else []
