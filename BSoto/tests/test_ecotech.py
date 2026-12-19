"""
Pruebas automáticas (no requieren internet: las respuestas HTTP se simulan).
Ejecutar desde la carpeta raíz:  python -m unittest -v
"""
import json
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

from ecotech import config
from ecotech.cliente_http import ClienteHTTP
from ecotech.errores import (AccesoDenegadoError, AutenticacionError, RecursoNoEncontradoError,
                             ServicioExternoError, ValidacionError)
from ecotech.persistencia import HistorialConsultas, leer_json
from ecotech.seguridad import (GestorAutenticacion, RepositorioUsuarios, Sesion, hashear_password,
                               requiere_sesion, verificar_password)
from ecotech.servicios import FUENTE_CONTINGENCIA, FUENTE_REAL, ServicioCambio, ServicioClima
from ecotech.validaciones import resolver_moneda, validar_ciudad, validar_monto

CLAVE_OK = "Segura#2026x"


def respuesta_falsa(codigo=200, cuerpo=None, texto=None):
    r = MagicMock()
    r.status_code = codigo
    contenido = texto if texto is not None else json.dumps(cuerpo or {})
    r.content = contenido.encode()
    if texto is not None:
        r.json.side_effect = requests.exceptions.JSONDecodeError("x", "doc", 0)
    else:
        r.json.return_value = cuerpo
    return r


class TestHash(unittest.TestCase):
    def test_hash_no_contiene_password_y_verifica(self):
        h = hashear_password(CLAVE_OK)
        self.assertNotIn(CLAVE_OK, h)
        self.assertTrue(verificar_password(CLAVE_OK, h))
        self.assertFalse(verificar_password("otra", h))

    def test_sal_distinta_por_hash(self):
        self.assertNotEqual(hashear_password(CLAVE_OK), hashear_password(CLAVE_OK))

    def test_hash_malformado_no_lanza(self):
        self.assertFalse(verificar_password(CLAVE_OK, "basura"))


class TestAutenticacion(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = RepositorioUsuarios(Path(self.tmp.name) / "u.json")
        self.repo.crear("byron", CLAVE_OK)
        self.auth = GestorAutenticacion(self.repo)

    def tearDown(self):
        self.tmp.cleanup()

    def test_login_ok(self):
        self.assertEqual(self.auth.iniciar_sesion("Byron", CLAVE_OK).usuario, "byron")

    def test_mensaje_generico(self):
        with self.assertRaises(AutenticacionError) as e1:
            self.auth.iniciar_sesion("byron", "mala")
        with self.assertRaises(AutenticacionError) as e2:
            self.auth.iniciar_sesion("noexiste", "mala")
        self.assertEqual(e1.exception.mensaje_usuario, e2.exception.mensaje_usuario)

    def test_vacios_rechazados(self):
        for u, p in [("", CLAVE_OK), ("byron", ""), ("   ", "   ")]:
            with self.assertRaises(AutenticacionError):
                self.auth.iniciar_sesion(u, p)

    def test_bloqueo_tras_intentos(self):
        for _ in range(config.MAX_INTENTOS_LOGIN):
            with self.assertRaises(AutenticacionError):
                self.auth.iniciar_sesion("byron", "mala")
        with self.assertRaises(AutenticacionError) as e:
            self.auth.iniciar_sesion("byron", CLAVE_OK)  # incluso con la clave correcta
        self.assertIn("bloqueada", e.exception.mensaje_usuario)

    def test_archivo_sin_texto_plano(self):
        self.assertNotIn(CLAVE_OK, (Path(self.tmp.name) / "u.json").read_text())

    def test_password_debil_rechazada(self):
        with self.assertRaises(ValidacionError):
            self.repo.crear("otro", "123456")


class TestControlAcceso(unittest.TestCase):
    class Falsa:
        sesion = None

        @requiere_sesion
        def accion(self):
            return "ok"

    def test_sin_sesion_bloquea(self):
        with self.assertRaises(AccesoDenegadoError):
            self.Falsa().accion()

    def test_sesion_expirada(self):
        obj = self.Falsa()
        obj.sesion = Sesion("byron", "admin", ultimo_uso=time.time() - 99999)
        with self.assertRaises(AccesoDenegadoError):
            obj.accion()

    def test_con_sesion_permite(self):
        obj = self.Falsa()
        obj.sesion = Sesion("byron", "admin")
        self.assertEqual(obj.accion(), "ok")


class TestValidaciones(unittest.TestCase):
    def test_ciudad(self):
        self.assertEqual(validar_ciudad("  San   Pedro de la Paz "), "San Pedro de la Paz")
        self.assertEqual(validar_ciudad("Concepción"), "Concepción")
        for mala in ["", "A", "Conce<script>", "1234", "'; DROP TABLE", "x" * 80]:
            with self.assertRaises(ValidacionError, msg=mala):
                validar_ciudad(mala)

    def test_monto(self):
        self.assertEqual(validar_monto("1.200.000"), Decimal("1200000"))
        self.assertEqual(validar_monto("1500000,50"), Decimal("1500000.50"))
        self.assertEqual(validar_monto("2500.75"), Decimal("2500.75"))
        self.assertEqual(validar_monto("10.123"), Decimal("10123"))  # punto = miles
        for malo in ["", "0", "-500", "abc", "1e9", "12,345", "999999999999"]:
            with self.assertRaises(ValidacionError, msg=malo):
                validar_monto(malo)

    def test_moneda(self):
        self.assertEqual(resolver_moneda("usd"), "USD")
        self.assertEqual(resolver_moneda("Perú"), "PEN")
        for mala in ["", "US", "DOLARES", "Narnia"]:
            with self.assertRaises(ValidacionError, msg=mala):
                resolver_moneda(mala)


class TestClienteHTTP(unittest.TestCase):
    def setUp(self):
        self.cliente = ClienteHTTP(timeout=2)

    def _con(self, **kw):
        return patch.object(self.cliente.sesion, "get", **kw)

    def test_codigos_http(self):
        for codigo in [400, 401, 403, 404, 429, 500, 503]:
            with self._con(return_value=respuesta_falsa(codigo, {"error": "detalle interno"})):
                with self.assertRaises(ServicioExternoError) as e:
                    self.cliente.get_json("https://x", "prueba")
                self.assertIn(str(codigo), e.exception.mensaje_usuario)
                self.assertNotIn("detalle interno", e.exception.mensaje_usuario)

    def test_errores_de_red(self):
        for exc in [requests.exceptions.ConnectTimeout(), requests.exceptions.ReadTimeout(),
                    requests.exceptions.ConnectionError(), requests.exceptions.SSLError()]:
            with self._con(side_effect=exc):
                with self.assertRaises(ServicioExternoError):
                    self.cliente.get_json("https://x", "prueba")

    def test_json_invalido(self):
        with self._con(return_value=respuesta_falsa(200, texto="<html>no json</html>")):
            with self.assertRaises(ServicioExternoError):
                self.cliente.get_json("https://x", "prueba")


GEO_OK = {"results": [{"name": "Concepción", "latitude": -36.82, "longitude": -73.04, "country": "Chile"}]}
METEO_OK = {"current": {"temperature_2m": 12.3, "relative_humidity_2m": 81,
                        "weather_code": 63, "wind_speed_10m": 22.0}}


class TestServicioClima(unittest.TestCase):
    def test_api_real_formato_open_meteo(self):
        cliente = ClienteHTTP()
        with patch.object(cliente.sesion, "get",
                          side_effect=[respuesta_falsa(200, GEO_OK), respuesta_falsa(200, METEO_OK)]):
            r, aviso = ServicioClima(cliente, modo_mock=False).consultar("Concepción")
        self.assertIsNone(aviso)
        self.assertEqual((r.fuente, r.estado, r.evaluacion), (FUENTE_REAL, "Lluvia moderada", "PRECAUCIÓN"))

    def test_ciudad_inexistente_no_usa_mock(self):
        cliente = ClienteHTTP()
        with patch.object(cliente.sesion, "get", return_value=respuesta_falsa(200, {})):
            with self.assertRaises(RecursoNoEncontradoError):
                ServicioClima(cliente, modo_mock=False).consultar("Xyzabc")

    def test_contingencia_sin_red(self):
        cliente = ClienteHTTP()
        with patch.object(cliente.sesion, "get", side_effect=requests.exceptions.ConnectionError()):
            r, aviso = ServicioClima(cliente, modo_mock=False).consultar("Concepción")
        self.assertEqual(r.fuente, FUENTE_CONTINGENCIA)
        self.assertIn("SIMULADOS", aviso)


class TestServicioCambio(unittest.TestCase):
    def test_api_abierta_y_calculo_decimal(self):
        cliente = ClienteHTTP()
        cuerpo = {"result": "success", "rates": {"USD": 0.001, "PEN": 0.004},
                  "time_last_update_utc": "Fri, 20 Nov 2026 00:00:01 +0000"}
        with patch.object(cliente.sesion, "get", return_value=respuesta_falsa(200, cuerpo)):
            r, aviso = ServicioCambio(cliente, modo_mock=False, api_key="").calcular_pago(Decimal("1000000"), "USD")
        self.assertIsNone(aviso)
        self.assertEqual((r.monto_convertido, r.fuente), ("1000.00", FUENTE_REAL))

    def test_key_va_en_header_no_en_url(self):
        cliente = ClienteHTTP()
        cuerpo = {"result": "success", "conversion_rates": {"USD": 0.001}}
        with patch.object(cliente.sesion, "get", return_value=respuesta_falsa(200, cuerpo)) as get:
            ServicioCambio(cliente, modo_mock=False, api_key="SECRETA123").calcular_pago(Decimal("100"), "USD")
        url = get.call_args.args[0]
        self.assertNotIn("SECRETA123", url)
        self.assertEqual(get.call_args.kwargs["headers"]["Authorization"], "Bearer SECRETA123")
        self.assertNotIn("SECRETA123", repr(ServicioCambio(cliente, api_key="SECRETA123")))

    def test_error_logico_con_200_activa_contingencia(self):
        cliente = ClienteHTTP()
        with patch.object(cliente.sesion, "get",
                          return_value=respuesta_falsa(200, {"result": "error", "error-type": "invalid-key"})):
            r, aviso = ServicioCambio(cliente, modo_mock=False, api_key="x").calcular_pago(Decimal("100"), "USD")
        self.assertEqual(r.fuente, FUENTE_CONTINGENCIA)
        self.assertIn("NO debe usarse", aviso)

    def test_moneda_no_disponible(self):
        with self.assertRaises(ValidacionError):
            ServicioCambio(modo_mock=True).calcular_pago(Decimal("100"), "ZZZ")


class TestPersistencia(unittest.TestCase):
    def test_historial_y_archivo_corrupto(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d) / "h.json"
            ruta.write_text("{corrupto")
            self.assertEqual(leer_json(ruta, []), [])          # no se cae
            h = HistorialConsultas(ruta)
            h.agregar("clima", "byron", {"ciudad": "Concepción"})
            self.assertEqual(h.ultimos()[0]["datos"]["ciudad"], "Concepción")


if __name__ == "__main__":
    unittest.main()
