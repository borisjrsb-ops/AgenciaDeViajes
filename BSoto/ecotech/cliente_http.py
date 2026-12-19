"""
Cliente HTTP común para todas las APIs (librería oficial `requests`).

Centraliza: timeout, verificación TLS, validación de códigos HTTP,
parseo de JSON y traducción de errores técnicos a mensajes seguros.
"""
import logging

import requests

from . import config
from .errores import ServicioExternoError

log = logging.getLogger(__name__)

# Mensajes seguros por código HTTP (no se muestra el cuerpo de la respuesta del servidor)
MENSAJES_HTTP = {
    400: "la solicitud enviada no es válida",
    401: "la credencial de acceso (API key) no es válida o falta",
    403: "el acceso al servicio fue denegado",
    404: "el recurso solicitado no existe en el servicio",
    429: "se superó el límite de consultas permitido; intente más tarde",
    500: "el servicio tuvo un error interno",
    502: "el servicio no está disponible temporalmente",
    503: "el servicio no está disponible temporalmente",
    504: "el servicio tardó demasiado en responder",
}

TAMANO_MAXIMO_RESPUESTA = 2 * 1024 * 1024  # 2 MB: protege contra respuestas desmedidas


class ClienteHTTP:
    def __init__(self, timeout: int = config.TIMEOUT_SEGUNDOS):
        self.timeout = timeout
        self.sesion = requests.Session()
        self.sesion.headers.update({
            "User-Agent": "EcoTechSolutions/1.0 (proyecto academico)",
            "Accept": "application/json",
        })

    def get_json(self, url: str, servicio: str, params: dict | None = None,
                 headers: dict | None = None) -> dict:
        """GET que devuelve un dict o lanza ServicioExternoError con mensaje seguro.

        Importante: nunca se registra la URL completa ni los headers en el log,
        porque podrían contener la API key.
        """
        try:
            respuesta = self.sesion.get(
                url, params=params, headers=headers,
                timeout=self.timeout, verify=True, allow_redirects=False,
            )
        # El orden importa: Timeout y SSLError son subclases de ConnectionError/RequestException
        except requests.exceptions.Timeout:
            log.error("[%s] Timeout tras %ss", servicio, self.timeout)
            raise ServicioExternoError(f"El servicio de {servicio} no respondió a tiempo.") from None
        except requests.exceptions.SSLError:
            log.error("[%s] Error de certificado TLS", servicio)
            raise ServicioExternoError(f"No se pudo establecer una conexión segura con el servicio de {servicio}.") from None
        except requests.exceptions.ConnectionError:
            log.error("[%s] Error de conexión (sin red o DNS)", servicio)
            raise ServicioExternoError(f"No hay conexión con el servicio de {servicio}. Revise su red.") from None
        except requests.exceptions.RequestException as e:
            log.error("[%s] Error de request: %s", servicio, type(e).__name__)
            raise ServicioExternoError(f"No se pudo consultar el servicio de {servicio}.") from None

        self._validar_estado(respuesta, servicio)

        if len(respuesta.content) > TAMANO_MAXIMO_RESPUESTA:
            log.error("[%s] Respuesta excede tamaño máximo", servicio)
            raise ServicioExternoError(f"El servicio de {servicio} entregó una respuesta inesperada.")

        try:
            datos = respuesta.json()
        except ValueError:  # incluye requests.exceptions.JSONDecodeError
            log.error("[%s] Respuesta no es JSON válido (HTTP %s)", servicio, respuesta.status_code)
            raise ServicioExternoError(f"El servicio de {servicio} entregó datos con formato inválido.") from None

        if not isinstance(datos, dict):
            log.error("[%s] JSON con estructura inesperada: %s", servicio, type(datos).__name__)
            raise ServicioExternoError(f"El servicio de {servicio} entregó datos con estructura inesperada.")
        return datos

    @staticmethod
    def _validar_estado(respuesta: requests.Response, servicio: str) -> None:
        codigo = respuesta.status_code
        if codigo == 200:
            return
        log.error("[%s] Código HTTP %s", servicio, codigo)
        if 300 <= codigo < 400:
            detalle = "redirigió la solicitud de forma inesperada"
        else:
            detalle = MENSAJES_HTTP.get(
                codigo, "el servicio rechazó la solicitud" if codigo < 500 else "el servicio tuvo un error"
            )
        raise ServicioExternoError(f"Servicio de {servicio}: {detalle} (código {codigo}).")
