"""
Jerarquía de excepciones propias.

Cada excepción lleva un mensaje SEGURO para mostrar al usuario.
Los detalles técnicos (tipo de error, código HTTP) se registran en el log,
nunca en el mensaje visible.
"""


class EcoTechError(Exception):
    """Base de todos los errores controlados del sistema."""

    def __init__(self, mensaje_usuario: str):
        super().__init__(mensaje_usuario)
        self.mensaje_usuario = mensaje_usuario


class ValidacionError(EcoTechError):
    """Entrada del usuario inválida."""


class AutenticacionError(EcoTechError):
    """Credenciales incorrectas o cuenta bloqueada."""


class AccesoDenegadoError(EcoTechError):
    """Intento de usar una función protegida sin sesión válida."""


class ServicioExternoError(EcoTechError):
    """Falla de red, HTTP o formato al consumir una API externa."""


class RecursoNoEncontradoError(EcoTechError):
    """La API respondió bien, pero el recurso pedido no existe (ej. ciudad)."""


class PersistenciaError(EcoTechError):
    """Error al leer o escribir archivos locales."""
