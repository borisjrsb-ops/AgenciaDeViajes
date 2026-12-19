"""
Alta de usuarios (script administrativo, separado de la app principal).

Uso: python crear_usuario.py
La contraseña se pide con getpass (no se ve en pantalla) y se guarda solo como hash.
"""
import getpass

from ecotech import config
from ecotech.errores import EcoTechError
from ecotech.seguridad import RepositorioUsuarios


def main() -> None:
    config.configurar_logging()
    repo = RepositorioUsuarios()
    print("=== EcoTech · Crear usuario ===")
    print("Contraseña: mínimo 10 caracteres, con mayúscula, minúscula, número y símbolo.")
    try:
        usuario = input("Nuevo usuario: ")
        password = getpass.getpass("Contraseña: ")
        confirmacion = getpass.getpass("Repita la contraseña: ")
        if password != confirmacion:
            print("✖ Las contraseñas no coinciden.")
            return
        rol = "admin" if not repo.hay_usuarios() else "operador"
        repo.crear(usuario, password, rol)
        print(f"✔ Usuario creado con rol '{rol}'. La contraseña se guardó hasheada (PBKDF2-SHA256).")
    except EcoTechError as e:
        print(f"✖ {e.mensaje_usuario}")
    except (KeyboardInterrupt, EOFError):
        print("\nOperación cancelada.")


if __name__ == "__main__":
    main()
