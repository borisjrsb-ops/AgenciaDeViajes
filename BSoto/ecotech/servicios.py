"""
Servicios externos del negocio.

- ServicioClima:  Open-Meteo (geocoding + pronóstico). Gratuita, no requiere API key.
- ServicioCambio: ExchangeRate-API. Con EXCHANGE_API_KEY usa el endpoint autenticado
                  (key enviada en header, no en la URL); sin key usa el endpoint abierto.

Ambos tienen un MODO CONTINGENCIA (mock): si la red o la API fallan, el flujo sigue
con datos simulados claramente marcados como tales, en vez de caerse.
"""
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal

from . import config
from .cliente_http import ClienteHTTP
from .errores import RecursoNoEncontradoError, ServicioExternoError, ValidacionError

log = logging.getLogger(__name__)

FUENTE_REAL = "API"
FUENTE_MOCK = "SIMULADO"          # modo mock forzado por configuración
FUENTE_CONTINGENCIA = "CONTINGENCIA"  # mock usado porque la API falló


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _exigir(datos: dict, *claves):
    """Navega un JSON anidado y falla con mensaje seguro si falta una clave."""
    actual = datos
    for clave in claves:
        if not isinstance(actual, dict) or clave not in actual:
            log.error("JSON sin el campo esperado: %s", ".".join(claves))
            raise ServicioExternoError("El servicio entregó datos incompletos.")
        actual = actual[clave]
    return actual


# =============================================================================
# CLIMA
# =============================================================================
# Códigos WMO usados por Open-Meteo
CODIGOS_CLIMA = {
    0: "Despejado", 1: "Mayormente despejado", 2: "Parcialmente nublado", 3: "Nublado",
    45: "Niebla", 48: "Niebla con escarcha",
    51: "Llovizna ligera", 53: "Llovizna moderada", 55: "Llovizna intensa",
    56: "Llovizna helada", 57: "Llovizna helada intensa",
    61: "Lluvia ligera", 63: "Lluvia moderada", 65: "Lluvia intensa",
    66: "Lluvia helada", 67: "Lluvia helada intensa",
    71: "Nieve ligera", 73: "Nieve moderada", 75: "Nieve intensa", 77: "Granizo fino",
    80: "Chubascos ligeros", 81: "Chubascos moderados", 82: "Chubascos violentos",
    85: "Chubascos de nieve", 86: "Chubascos de nieve intensos",
    95: "Tormenta eléctrica", 96: "Tormenta con granizo", 99: "Tormenta con granizo intenso",
}
CODIGOS_NO_APTOS = {65, 67, 75, 82, 86, 95, 96, 99}
CODIGOS_PRECAUCION = {45, 48, 53, 55, 56, 57, 61, 63, 66, 71, 73, 77, 80, 81, 85}


@dataclass
class ResultadoClima:
    ciudad: str
    pais: str
    temperatura_c: float
    humedad_pct: float
    viento_kmh: float
    codigo_clima: int
    estado: str
    evaluacion: str
    motivos: list = field(default_factory=list)
    fuente: str = FUENTE_REAL
    fecha_consulta: str = field(default_factory=_ahora)

    def a_dict(self) -> dict:
        return asdict(self)


def evaluar_condiciones(temp: float, humedad: float, viento: float, codigo: int) -> tuple[str, list]:
    """Regla de negocio: ¿se pueden ejecutar actividades de terreno hoy?"""
    no_apto, precaucion = [], []
    if codigo in CODIGOS_NO_APTOS:
        no_apto.append(f"clima severo ({CODIGOS_CLIMA.get(codigo, 'desconocido').lower()})")
    elif codigo in CODIGOS_PRECAUCION:
        precaucion.append(f"precipitación o baja visibilidad ({CODIGOS_CLIMA.get(codigo, '').lower()})")
    if viento >= 50:
        no_apto.append(f"viento fuerte ({viento:.0f} km/h)")
    elif viento >= 30:
        precaucion.append(f"viento moderado ({viento:.0f} km/h)")
    if temp <= 0 or temp >= 35:
        precaucion.append(f"temperatura extrema ({temp:.1f} °C)")
    if humedad >= 90:
        precaucion.append(f"humedad muy alta ({humedad:.0f}%)")

    if no_apto:
        return "NO APTO", no_apto + precaucion
    if precaucion:
        return "PRECAUCIÓN", precaucion
    return "APTO", ["condiciones favorables para trabajo en terreno"]


class ServicioClima:
    URL_GEOCODING = "https://geocoding-api.open-meteo.com/v1/search"
    URL_PRONOSTICO = "https://api.open-meteo.com/v1/forecast"
    NOMBRE = "clima"

    def __init__(self, cliente: ClienteHTTP | None = None, modo_mock: bool = config.MODO_MOCK):
        self.cliente = cliente or ClienteHTTP()
        self.modo_mock = modo_mock

    def consultar(self, ciudad: str) -> tuple[ResultadoClima, str | None]:
        """Devuelve (resultado, aviso). `aviso` explica si se usó contingencia."""
        if self.modo_mock:
            return self._simulado(ciudad, FUENTE_MOCK), "Modo simulado activo (ECOTECH_MODO_MOCK=1)."
        try:
            return self._consultar_api(ciudad), None
        except ServicioExternoError as e:
            # La ciudad inexistente NO llega aquí (RecursoNoEncontradoError no se oculta con mock)
            log.warning("Clima: se activa contingencia")
            aviso = f"{e.mensaje_usuario} Se muestran DATOS SIMULADOS de contingencia."
            return self._simulado(ciudad, FUENTE_CONTINGENCIA), aviso

    def _consultar_api(self, ciudad: str) -> ResultadoClima:
        geo = self.cliente.get_json(
            self.URL_GEOCODING, self.NOMBRE,
            params={"name": ciudad, "count": 1, "language": "es", "format": "json"},
        )
        resultados = geo.get("results") or []
        if not resultados:
            raise RecursoNoEncontradoError(f"No se encontró la ciudad '{ciudad}'.")
        lugar = resultados[0]
        lat, lon = float(_exigir(lugar, "latitude")), float(_exigir(lugar, "longitude"))

        pronostico = self.cliente.get_json(
            self.URL_PRONOSTICO, self.NOMBRE,
            params={
                "latitude": lat, "longitude": lon, "timezone": "auto",
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
            },
        )
        actual = _exigir(pronostico, "current")
        try:
            temp = float(_exigir(actual, "temperature_2m"))
            humedad = float(_exigir(actual, "relative_humidity_2m"))
            viento = float(_exigir(actual, "wind_speed_10m"))
            codigo = int(_exigir(actual, "weather_code"))
        except (TypeError, ValueError):
            raise ServicioExternoError("El servicio de clima entregó valores no numéricos.") from None

        evaluacion, motivos = evaluar_condiciones(temp, humedad, viento, codigo)
        return ResultadoClima(
            ciudad=str(lugar.get("name", ciudad)), pais=str(lugar.get("country", "-")),
            temperatura_c=temp, humedad_pct=humedad, viento_kmh=viento, codigo_clima=codigo,
            estado=CODIGOS_CLIMA.get(codigo, "Desconocido"), evaluacion=evaluacion, motivos=motivos,
        )

    @staticmethod
    def _simulado(ciudad: str, fuente: str) -> ResultadoClima:
        temp, humedad, viento, codigo = 14.0, 72.0, 18.0, 2
        evaluacion, motivos = evaluar_condiciones(temp, humedad, viento, codigo)
        return ResultadoClima(
            ciudad=ciudad, pais="(simulado)", temperatura_c=temp, humedad_pct=humedad,
            viento_kmh=viento, codigo_clima=codigo, estado=CODIGOS_CLIMA[codigo],
            evaluacion=evaluacion, motivos=motivos, fuente=fuente,
        )


# =============================================================================
# TIPO DE CAMBIO / PAGOS INTERNACIONALES
# =============================================================================
# Tasas simuladas: cuántas unidades de la moneda extranjera equivale 1 CLP (aprox., solo referencia)
TASAS_SIMULADAS_CLP = {
    "CLP": 1.0, "USD": 0.00106, "EUR": 0.00092, "GBP": 0.00080, "ARS": 1.45,
    "PEN": 0.0040, "BOB": 0.0073, "BRL": 0.0058, "COP": 4.30, "MXN": 0.0195,
    "UYU": 0.043, "PYG": 7.9, "CAD": 0.00148, "JPY": 0.162, "CNY": 0.0076, "AUD": 0.00162,
}


@dataclass
class ResultadoPago:
    monto_clp: str
    moneda_destino: str
    tasa: str
    monto_convertido: str
    equivalencia: str
    fuente: str
    fecha_tasa: str
    fecha_consulta: str = field(default_factory=_ahora)

    def a_dict(self) -> dict:
        return asdict(self)


class ServicioCambio:
    URL_ABIERTA = "https://open.er-api.com/v6/latest/{base}"
    URL_AUTENTICADA = "https://v6.exchangerate-api.com/v6/latest/{base}"
    NOMBRE = "tipo de cambio"

    def __init__(self, cliente: ClienteHTTP | None = None, modo_mock: bool = config.MODO_MOCK,
                 api_key: str | None = None):
        self.cliente = cliente or ClienteHTTP()
        self.modo_mock = modo_mock
        self._api_key = api_key if api_key is not None else config.obtener_api_key_cambio()

    def __repr__(self) -> str:  # evita que la key aparezca si se imprime el objeto
        return f"ServicioCambio(modo_mock={self.modo_mock}, api_key={'***' if self._api_key else None})"

    def obtener_tasas(self, base: str = config.MONEDA_BASE) -> tuple[dict, str, str, str | None]:
        """Devuelve (tasas, fuente, fecha_tasa, aviso)."""
        if self.modo_mock:
            return TASAS_SIMULADAS_CLP, FUENTE_MOCK, _ahora(), "Modo simulado activo (ECOTECH_MODO_MOCK=1)."
        try:
            tasas, fecha = self._consultar_api(base)
            return tasas, FUENTE_REAL, fecha, None
        except ServicioExternoError as e:
            log.warning("Tipo de cambio: se activa contingencia")
            aviso = (f"{e.mensaje_usuario} Se usan TASAS SIMULADAS: el resultado es solo "
                     "referencial y NO debe usarse para un pago real.")
            return TASAS_SIMULADAS_CLP, FUENTE_CONTINGENCIA, _ahora(), aviso

    def _consultar_api(self, base: str) -> tuple[dict, str]:
        if self._api_key:
            datos = self.cliente.get_json(
                self.URL_AUTENTICADA.format(base=base), self.NOMBRE,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
            clave_tasas = "conversion_rates"
        else:
            datos = self.cliente.get_json(self.URL_ABIERTA.format(base=base), self.NOMBRE)
            clave_tasas = "rates"

        if datos.get("result") != "success":
            # La API puede responder 200 con un error lógico (ej. "invalid-key")
            log.error("Tipo de cambio: result=%s error-type=%s", datos.get("result"), datos.get("error-type"))
            raise ServicioExternoError("El servicio de tipo de cambio rechazó la consulta.")

        tasas = _exigir(datos, clave_tasas)
        if not isinstance(tasas, dict) or not tasas:
            raise ServicioExternoError("El servicio de tipo de cambio entregó datos vacíos.")
        return tasas, str(datos.get("time_last_update_utc", _ahora()))

    def calcular_pago(self, monto_clp: Decimal, moneda: str) -> tuple[ResultadoPago, str | None]:
        if moneda == config.MONEDA_BASE:
            raise ValidacionError("La moneda destino es la misma que la base (CLP); no hay conversión.")
        tasas, fuente, fecha_tasa, aviso = self.obtener_tasas()
        if moneda not in tasas:
            raise ValidacionError(f"La moneda '{moneda}' no está disponible en el servicio.")
        try:
            tasa = Decimal(str(tasas[moneda]))
        except Exception:
            raise ServicioExternoError("El servicio entregó una tasa inválida.") from None
        if tasa <= 0:
            raise ServicioExternoError("El servicio entregó una tasa inválida.")

        # Decimal evita errores de redondeo de float en cálculos de dinero
        convertido = (monto_clp * tasa).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        clp_por_unidad = (Decimal(1) / tasa).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        return ResultadoPago(
            monto_clp=str(monto_clp), moneda_destino=moneda, tasa=str(tasa),
            monto_convertido=str(convertido), equivalencia=f"1 {moneda} = {clp_por_unidad} CLP",
            fuente=fuente, fecha_tasa=fecha_tasa,
        ), aviso
