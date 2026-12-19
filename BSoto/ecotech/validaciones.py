"""
Validación de entradas (lista blanca).

Principio: se define lo que SÍ es válido y se rechaza todo lo demás.
Todas las funciones devuelven el valor ya normalizado o lanzan ValidacionError.
"""
import re
import unicodedata
from decimal import Decimal, InvalidOperation

from .errores import ValidacionError

# Letras (incluye tildes y ñ), espacios, punto, apóstrofo y guion. 2 a 60 caracteres.
_PATRON_CIUDAD = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ][A-Za-zÁÉÍÓÚÜÑáéíóúüñ .'\-]{1,59}$")
_PATRON_USUARIO = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
_PATRON_MONEDA = re.compile(r"^[A-Z]{3}$")

MONTO_MAXIMO = Decimal("100000000")  # 100 millones CLP: tope razonable para un pago

# Países donde opera EcoTech y su moneda (ISO 4217)
PAISES_MONEDA = {
    "chile": "CLP", "argentina": "ARS", "peru": "PEN", "bolivia": "BOB",
    "brasil": "BRL", "colombia": "COP", "mexico": "MXN", "uruguay": "UYU",
    "paraguay": "PYG", "ecuador": "USD", "estados unidos": "USD", "eeuu": "USD",
    "espana": "EUR", "alemania": "EUR", "francia": "EUR", "reino unido": "GBP",
    "canada": "CAD", "japon": "JPY", "china": "CNY", "australia": "AUD",
}


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


def validar_no_vacio(valor: str, campo: str) -> str:
    if valor is None or not valor.strip():
        raise ValidacionError(f"El campo '{campo}' no puede estar vacío.")
    return valor.strip()


def validar_usuario(valor: str) -> str:
    valor = validar_no_vacio(valor, "usuario")
    if not _PATRON_USUARIO.fullmatch(valor):
        raise ValidacionError("El usuario debe tener 3-30 caracteres: letras, números, '_' o '.'.")
    return valor.lower()


def validar_password_login(valor: str) -> str:
    """En el login solo se verifica que no esté vacía ni sea absurda (no se revela la política)."""
    if not valor:
        raise ValidacionError("La contraseña no puede estar vacía.")
    if len(valor) > 128:
        raise ValidacionError("Usuario o contraseña incorrectos.")
    return valor


def validar_password_nueva(valor: str) -> str:
    """Política de contraseña al crear usuarios."""
    if not valor or len(valor) < 10:
        raise ValidacionError("La contraseña debe tener al menos 10 caracteres.")
    if len(valor) > 128:
        raise ValidacionError("La contraseña no puede superar 128 caracteres.")
    if not (re.search(r"[a-z]", valor) and re.search(r"[A-Z]", valor)
            and re.search(r"\d", valor) and re.search(r"[^A-Za-z0-9]", valor)):
        raise ValidacionError("La contraseña debe incluir mayúscula, minúscula, número y símbolo.")
    return valor


def validar_ciudad(valor: str) -> str:
    valor = " ".join(validar_no_vacio(valor, "ciudad").split())  # colapsa espacios
    if not _PATRON_CIUDAD.fullmatch(valor):
        raise ValidacionError("Ciudad inválida: use solo letras, espacios, '.', \"'\" o '-' (2 a 60 caracteres).")
    return valor


def validar_monto(valor: str) -> Decimal:
    """Monto positivo con máximo 2 decimales. Acepta '1.500.000' o '1500000,50'."""
    texto = validar_no_vacio(valor, "monto").replace(" ", "")
    # Formato chileno: punto como separador de miles y coma decimal
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif texto.count(".") > 1 or re.fullmatch(r"\d{1,3}(\.\d{3})+", texto):
        texto = texto.replace(".", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", texto):
        raise ValidacionError("Monto inválido: ingrese un número positivo (máximo 2 decimales).")
    try:
        monto = Decimal(texto)
    except InvalidOperation:
        raise ValidacionError("Monto inválido.") from None
    if monto <= 0:
        raise ValidacionError("El monto debe ser mayor que cero.")
    if monto > MONTO_MAXIMO:
        raise ValidacionError("El monto supera el máximo permitido para un pago (100.000.000 CLP).")
    return monto


def resolver_moneda(valor: str) -> str:
    """Acepta un código ISO 4217 (USD) o un nombre de país (Perú) y devuelve el código."""
    valor = validar_no_vacio(valor, "país o moneda")
    if len(valor) > 40:
        raise ValidacionError("Entrada demasiado larga.")
    candidato = valor.upper()
    if _PATRON_MONEDA.fullmatch(candidato):
        return candidato
    pais = _sin_tildes(valor.lower())
    if pais in PAISES_MONEDA:
        return PAISES_MONEDA[pais]
    raise ValidacionError("Ingrese un código de moneda de 3 letras (ej. USD) o un país soportado (ej. Perú).")
