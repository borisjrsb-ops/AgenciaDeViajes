"""
Interfaz de consola de la extensión EcoTech Solutions.

Flujo: login obligatorio -> menú. Las funciones de negocio están protegidas con
@requiere_sesion, por lo que no se pueden ejecutar sin una sesión válida aunque
alguien llame al método directamente.
"""
import getpass
import logging

from . import config
from .errores import AccesoDenegadoError, AutenticacionError, EcoTechError
from .persistencia import HistorialConsultas
from .seguridad import GestorAutenticacion, RepositorioUsuarios, Sesion, requiere_sesion
from .servicios import ServicioCambio, ServicioClima
from .validaciones import resolver_moneda, validar_ciudad, validar_monto

log = logging.getLogger(__name__)


def _fmt(numero: str) -> str:
    """'1500000.50' -> '1.500.000,50' (formato chileno)."""
    entero, _, dec = numero.partition(".")
    signo = "-" if entero.startswith("-") else ""
    entero = entero.lstrip("-")
    con_miles = f"{int(entero):,}".replace(",", ".")
    return f"{signo}{con_miles},{dec}" if dec else f"{signo}{con_miles}"


class AplicacionEcoTech:
    def __init__(self):
        self.repo = RepositorioUsuarios()
        self.auth = GestorAutenticacion(self.repo)
        self.clima = ServicioClima()
        self.cambio = ServicioCambio()
        self.historial = HistorialConsultas()
        self.sesion: Sesion | None = None

    # --- Autenticación -------------------------------------------------------
    def login(self) -> bool:
        if not self.repo.hay_usuarios():
            print("\nNo hay usuarios registrados. Ejecute primero:  python crear_usuario.py")
            return False
        print("\n=== EcoTech Solutions · Inicio de sesión ===")
        for intento in range(1, config.MAX_INTENTOS_LOGIN + 1):
            usuario = input("Usuario: ")
            password = getpass.getpass("Contraseña: ")  # no se muestra en pantalla
            try:
                self.sesion = self.auth.iniciar_sesion(usuario, password)
                print(f"\nBienvenido/a, {self.sesion.usuario} (rol: {self.sesion.rol}).")
                return True
            except AutenticacionError as e:
                print(f"  ✖ {e.mensaje_usuario} (intento {intento}/{config.MAX_INTENTOS_LOGIN})")
            finally:
                password = None  # no mantener la contraseña en memoria más de lo necesario
        print("Demasiados intentos fallidos. El programa se cerrará.")
        return False

    # --- Funciones protegidas ------------------------------------------------
    @requiere_sesion
    def consultar_clima(self) -> None:
        ciudad = validar_ciudad(input("Ciudad del proyecto (ej. Concepción): "))
        resultado, aviso = self.clima.consultar(ciudad)
        if aviso:
            print(f"\n  ⚠ {aviso}")
        print(f"\n--- Clima en {resultado.ciudad}, {resultado.pais} [{resultado.fuente}] ---")
        print(f"  Estado:      {resultado.estado}")
        print(f"  Temperatura: {resultado.temperatura_c:.1f} °C")
        print(f"  Humedad:     {resultado.humedad_pct:.0f} %")
        print(f"  Viento:      {resultado.viento_kmh:.0f} km/h")
        print(f"  Evaluación para trabajo en terreno: {resultado.evaluacion}")
        for motivo in resultado.motivos:
            print(f"    - {motivo}")
        self.historial.agregar("clima", self.sesion.usuario, resultado.a_dict())
        print("  (Consulta guardada en el historial)")

    @requiere_sesion
    def calcular_pago(self) -> None:
        monto = validar_monto(input("Monto a pagar en CLP (ej. 1.200.000): "))
        moneda = resolver_moneda(input("País o moneda destino (ej. Perú o USD): "))
        resultado, aviso = self.cambio.calcular_pago(monto, moneda)
        if aviso:
            print(f"\n  ⚠ {aviso}")
        print(f"\n--- Pago internacional [{resultado.fuente}] ---")
        print(f"  Monto origen:   {_fmt(resultado.monto_clp)} CLP")
        print(f"  Tipo de cambio: {resultado.equivalencia}")
        print(f"  Monto a pagar:  {_fmt(resultado.monto_convertido)} {resultado.moneda_destino}")
        print(f"  Fecha de la tasa: {resultado.fecha_tasa}")
        self.historial.agregar("pago", self.sesion.usuario, resultado.a_dict())
        print("  (Cálculo guardado en el historial)")

    @requiere_sesion
    def ver_historial(self) -> None:
        registros = self.historial.ultimos(10)
        if not registros:
            print("\nAún no hay consultas registradas.")
            return
        print("\n--- Últimas consultas ---")
        for r in registros:
            d = r.get("datos", {})
            if r.get("tipo") == "clima":
                detalle = f"{d.get('ciudad')}: {d.get('temperatura_c')} °C, {d.get('evaluacion')}"
            else:
                detalle = f"{d.get('monto_clp')} CLP -> {d.get('monto_convertido')} {d.get('moneda_destino')}"
            print(f"  {r.get('fecha')} | {r.get('usuario')} | {r.get('tipo'):5} | {detalle} [{d.get('fuente')}]")

    # --- Menú ----------------------------------------------------------------
    def ejecutar(self) -> None:
        if not self.login():
            return
        if config.MODO_MOCK:
            print("  (Ejecutando en MODO SIMULADO: no se consultarán APIs reales)")
        opciones = {"1": self.consultar_clima, "2": self.calcular_pago, "3": self.ver_historial}
        while True:
            print("\n=== Menú principal ===")
            print("1) Consultar clima para planificación de proyecto")
            print("2) Calcular pago internacional")
            print("3) Ver historial de consultas")
            print("0) Cerrar sesión y salir")
            opcion = input("Opción: ").strip()
            if opcion == "0":
                log.info("Logout: %s", self.sesion.usuario if self.sesion else "-")
                self.sesion = None
                print("Sesión cerrada. ¡Hasta pronto!")
                return
            accion = opciones.get(opcion)
            if accion is None:
                print("Opción no válida.")
                continue
            try:
                accion()
            except AccesoDenegadoError as e:
                print(f"  ✖ {e.mensaje_usuario}")
                if not self.login():
                    return
            except EcoTechError as e:
                # Errores esperados (validación, servicio, persistencia): mensaje limpio
                print(f"  ✖ {e.mensaje_usuario}")
            except Exception:
                # Error no previsto: detalle técnico solo al log, nunca al usuario
                log.exception("Error inesperado en la opción %s", opcion)
                print("  ✖ Ocurrió un error inesperado. La operación se canceló; el sistema sigue disponible.")


def main() -> None:
    config.configurar_logging()
    try:
        AplicacionEcoTech().ejecutar()
    except (KeyboardInterrupt, EOFError):
        print("\nEjecución interrumpida por el usuario.")
    except Exception:
        logging.getLogger(__name__).exception("Error fatal no controlado")
        print("\nOcurrió un error inesperado y el programa debe cerrarse. Revise logs/ecotech.log.")
