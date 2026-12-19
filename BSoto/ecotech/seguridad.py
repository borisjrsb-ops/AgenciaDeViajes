"""
Autenticación y control de acceso.

- Contraseñas hasheadas con PBKDF2-HMAC-SHA256 (librería estándar hashlib),
  sal aleatoria de 16 bytes por usuario y 600.000 iteraciones (recomendación OWASP).
- Comparación en tiempo constante (hmac.compare_digest).
- Mensaje genérico ante fallos: no revela si el usuario existe.
- Bloqueo temporal tras varios intentos fallidos.
- Sesión con expiración por inactividad y decorador @requiere_sesion.
"""
import functools
import hashlib
import hmac
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .errores import AccesoDenegadoError, AutenticacionError, ValidacionError
from .persistencia import escribir_json, leer_json
from .validaciones import validar_password_login, validar_password_nueva, validar_usuario

log = logging.getLogger(__name__)

ALGORITMO = "pbkdf2_sha256"
ITERACIONES = 600_000
LARGO_SAL = 16


# --- Hash de contraseñas -----------------------------------------------------
def hashear_password(password: str, iteraciones: int = ITERACIONES) -> str:
    sal = os.urandom(LARGO_SAL)
    derivada = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), sal, iteraciones)
    # Formato autodescriptivo: permite subir iteraciones en el futuro sin romper hashes antiguos
    return f"{ALGORITMO}${iteraciones}${sal.hex()}${derivada.hex()}"


def verificar_password(password: str, hash_guardado: str) -> bool:
    try:
        algoritmo, iteraciones, sal_hex, derivada_hex = hash_guardado.split("$")
        if algoritmo != ALGORITMO:
            return False
        calculada = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(sal_hex), int(iteraciones)
        )
        return hmac.compare_digest(calculada, bytes.fromhex(derivada_hex))
    except (ValueError, TypeError):
        return False  # hash mal formado = credencial inválida, nunca excepción


# Hash "señuelo": se verifica contra él cuando el usuario no existe,
# para que el tiempo de respuesta no delate qué usuarios existen.
_HASH_SENUELO = hashear_password("senuelo-no-es-una-clave-real")


# --- Repositorio de usuarios -------------------------------------------------
class RepositorioUsuarios:
    def __init__(self, ruta: Path = config.ARCHIVO_USUARIOS):
        self.ruta = ruta

    def _cargar(self) -> dict:
        datos = leer_json(self.ruta, {})
        return datos if isinstance(datos, dict) else {}

    def hay_usuarios(self) -> bool:
        return bool(self._cargar())

    def obtener(self, usuario: str) -> dict | None:
        return self._cargar().get(usuario)

    def guardar(self, usuario: str, registro: dict) -> None:
        datos = self._cargar()
        datos[usuario] = registro
        escribir_json(self.ruta, datos)

    def crear(self, usuario: str, password: str, rol: str = "operador") -> None:
        usuario = validar_usuario(usuario)
        validar_password_nueva(password)
        if self.obtener(usuario):
            raise ValidacionError("El usuario ya existe.")
        self.guardar(usuario, {
            "hash": hashear_password(password),
            "rol": rol,
            "intentos_fallidos": 0,
            "bloqueado_hasta": 0,
        })
        log.info("Usuario creado: %s (rol=%s)", usuario, rol)


# --- Sesión ------------------------------------------------------------------
@dataclass
class Sesion:
    usuario: str
    rol: str
    ultimo_uso: float = field(default_factory=time.time)

    def vigente(self) -> bool:
        return (time.time() - self.ultimo_uso) < config.MINUTOS_SESION * 60

    def renovar(self) -> None:
        self.ultimo_uso = time.time()


class GestorAutenticacion:
    MENSAJE_GENERICO = "Usuario o contraseña incorrectos."

    def __init__(self, repositorio: RepositorioUsuarios | None = None):
        self.repo = repositorio or RepositorioUsuarios()

    def iniciar_sesion(self, usuario: str, password: str) -> Sesion:
        try:
            usuario = validar_usuario(usuario)
            validar_password_login(password)
        except ValidacionError as e:
            raise AutenticacionError(e.mensaje_usuario) from None

        registro = self.repo.obtener(usuario)
        if registro is None:
            verificar_password(password, _HASH_SENUELO)  # igualar tiempos
            log.warning("Login fallido: usuario inexistente")
            raise AutenticacionError(self.MENSAJE_GENERICO)

        ahora = time.time()
        if registro.get("bloqueado_hasta", 0) > ahora:
            minutos = int((registro["bloqueado_hasta"] - ahora) // 60) + 1
            log.warning("Login rechazado: cuenta bloqueada (%s)", usuario)
            raise AutenticacionError(f"Cuenta bloqueada temporalmente. Intente en {minutos} minuto(s).")

        if not verificar_password(password, registro.get("hash", "")):
            registro["intentos_fallidos"] = registro.get("intentos_fallidos", 0) + 1
            if registro["intentos_fallidos"] >= config.MAX_INTENTOS_LOGIN:
                registro["bloqueado_hasta"] = ahora + config.MINUTOS_BLOQUEO * 60
                registro["intentos_fallidos"] = 0
                log.warning("Cuenta bloqueada por intentos fallidos: %s", usuario)
            self.repo.guardar(usuario, registro)
            log.warning("Login fallido: contraseña incorrecta (%s)", usuario)
            raise AutenticacionError(self.MENSAJE_GENERICO)

        registro["intentos_fallidos"] = 0
        registro["bloqueado_hasta"] = 0
        self.repo.guardar(usuario, registro)
        log.info("Login exitoso: %s", usuario)
        return Sesion(usuario=usuario, rol=registro.get("rol", "operador"))


def requiere_sesion(metodo):
    """Decorador: bloquea la ejecución si no hay sesión válida (o expiró)."""

    @functools.wraps(metodo)
    def envoltura(self, *args, **kwargs):
        sesion: Sesion | None = getattr(self, "sesion", None)
        if sesion is None:
            raise AccesoDenegadoError("Debe iniciar sesión para usar esta función.")
        if not sesion.vigente():
            self.sesion = None
            raise AccesoDenegadoError("Su sesión expiró por inactividad. Inicie sesión nuevamente.")
        sesion.renovar()
        return metodo(self, *args, **kwargs)

    return envoltura
