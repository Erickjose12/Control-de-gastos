import os
import sys


# Cambia TU_USUARIO por tu usuario real de PythonAnywhere.
PROJECT_DIR = "/home/ejestrada26/Control-de-gastos"
DATA_DIR = "/home/ejestrada26/finanzas_data"

if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

os.environ["FINANZAS_DATA_DIR"] = DATA_DIR
os.environ["FINANZAS_AUTH"] = "1"
os.environ["FINANZAS_USER"] = "erick"
os.environ["FINANZAS_PASSWORD"] = "CAMBIA_ESTA_CLAVE"
os.environ["FINANZAS_SESSION_SECRET"] = "CAMBIA_ESTE_TEXTO_LARGO_ALEATORIO"

# Recuperar la contraseña por correo (opcional). Con Gmail: activa la verificacion en dos pasos y crea una
# "contraseña de aplicacion" en https://myaccount.google.com/apppasswords (NO uses tu contraseña normal).
# FINANZAS_PUBLIC_URL es obligatorio para armar el enlace del correo.
# os.environ["FINANZAS_PUBLIC_URL"] = "https://TU_USUARIO.pythonanywhere.com"
# os.environ["FINANZAS_SMTP_HOST"] = "smtp.gmail.com"
# os.environ["FINANZAS_SMTP_PORT"] = "587"
# os.environ["FINANZAS_SMTP_USER"] = "tu-correo@gmail.com"
# os.environ["FINANZAS_SMTP_PASSWORD"] = "contraseña-de-aplicacion"

# Para que el limite de intentos de inicio de sesion distinga a cada visitante detras del proxy.
os.environ["FINANZAS_TRUST_PROXY"] = "1"

# La cookie de sesion solo viaja por https. Activa tambien «Force HTTPS» en la pestaña Web.
os.environ["FINANZAS_SECURE_COOKIE"] = "1"

from wsgi import application  # noqa: E402
