from flask import Flask, request, jsonify
from flask_cors import CORS
import pytesseract
from PIL import Image
import io
import re
import pyodbc
from datetime import date

app = Flask(__name__)
CORS(app)

# Ruta de Tesseract
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# Conexión a SQL Server
CONNECTION_STRING = (
    "DRIVER={ODBC Driver 17 for SQL Server};"
    "SERVER=10.1.27.18;"
    "DATABASE=BDSipan;"
    "UID=Desarrollo;"
    "PWD=@Des@rrollo+*2025;"
    "TrustServerCertificate=yes;"
)

def get_connection():
    return pyodbc.connect(CONNECTION_STRING)

def extraer_dni(texto_ocr):
    """Extrae el DNI del texto del carnet (8 dígitos)"""
    patron_dni = re.search(r'DNI[:\s]*(\d{8})', texto_ocr, re.IGNORECASE)
    if patron_dni:
        return patron_dni.group(1)
    numeros = re.findall(r'\b\d{8}\b', texto_ocr)
    if numeros:
        return numeros[0]
    return None

def consultar_todo(dni):
    """
    Busca persona por DNI, verifica si es trabajador y trae papeletas de hoy.
    Todo en una sola conexión.
    """
    try:
        conn = get_connection()
        cursor = conn.cursor()

        # 1. Obtener cPerCodigo a partir del DNI
        cursor.execute("""
            SELECT cPerCodigo 
            FROM PerIdentifica 
            WHERE cPerIdeNumero = ? AND nPerIdeTipo = 25
        """, dni)
        fila_dni = cursor.fetchone()

        if not fila_dni:
            cursor.close()
            conn.close()
            return {
                "encontrado":   False,
                "esTrabajador": False,
                "mensaje":      "DNI no encontrado en el sistema"
            }

        codigo = fila_dni[0].strip()

        # 2. Obtener datos de la persona
        cursor.execute("""
            SELECT cPerCodigo, cPerNombre, cPerApellPat, cPerApellido, nPerEstado 
            FROM Persona 
            WHERE cPerCodigo = ?
        """, codigo)
        fila_persona = cursor.fetchone()

        if not fila_persona:
            cursor.close()
            conn.close()
            return {
                "encontrado":   False,
                "esTrabajador": False,
                "mensaje":      "Persona no encontrada"
            }

        persona = {
            "codigo":      fila_persona[0].strip() if fila_persona[0] else "",
            "nombre":      fila_persona[1].strip() if fila_persona[1] else "",
            "apellidoPat": fila_persona[2].strip() if fila_persona[2] else "",
            "apellidoMat": fila_persona[3].strip() if fila_persona[3] else "",
            "estado":      fila_persona[4]
        }

        # 3. Verificar si tiene asignación activa
        cursor.execute("""
            SELECT COUNT(*) FROM PerHstAsignacion WHERE cPerCodigo = ?
        """, codigo)
        count = cursor.fetchone()[0]
        es_trabajador = count > 0

        # 4. Traer papeletas del año con stored procedure
        cursor.execute("EXEC [Traer_Papeletas_X_Dni] ?", dni)
        columnas  = [col[0] for col in cursor.description]
        filas     = cursor.fetchall()

        todas_papeletas = []
        for fila in filas:
            papeleta = {}
            for i, col in enumerate(columnas):
                valor = fila[i]
                if hasattr(valor, 'isoformat'):
                    valor = str(valor)
                papeleta[col] = valor
            todas_papeletas.append(papeleta)

        # 5. Filtrar papeletas de hoy
        hoy = date.today().strftime("%d/%m/%Y")
        papeletas_hoy = [p for p in todas_papeletas if p.get("Fecha") == hoy]

        cursor.close()
        conn.close()

        return {
            "encontrado":       True,
            "esTrabajador":     es_trabajador,
            "persona":          persona,
            "papeletasHoy":     papeletas_hoy,
            "totalPapeletas":   len(todas_papeletas)
        }

    except Exception as e:
        print(f"Error BD: {e}")
        return None

@app.route('/escanear', methods=['POST'])
def escanear():
    try:
        if 'imagen' not in request.files:
            return jsonify({"error": "No se recibió imagen"}), 400

        archivo     = request.files['imagen']
        imagen_bytes = archivo.read()
        imagen      = Image.open(io.BytesIO(imagen_bytes))
        imagen      = imagen.convert('L')

        config = '--oem 3 --psm 6'
        texto  = pytesseract.image_to_string(imagen, lang='spa+eng', config=config)

        print("=== TEXTO DETECTADO ===")
        print(texto)
        print("=======================")

        dni = extraer_dni(texto)
        print(f"DNI detectado: {dni}")

        if not dni:
            return jsonify({
                "encontrado":   False,
                "esTrabajador": False,
                "mensaje":      "❌ No se pudo leer el DNI del carnet",
                "texto_ocr":    texto
            })

        resultado = consultar_todo(dni)

        if resultado is None:
            return jsonify({
                "encontrado":   False,
                "esTrabajador": False,
                "mensaje":      "❌ Error al consultar la base de datos",
                "dni_detectado": dni,
                "texto_ocr":    texto
            })

        resultado["dni_detectado"] = dni
        resultado["texto_ocr"]     = texto

        return jsonify(resultado)

    except Exception as e:
        print(f"Error general: {e}")
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    print("🚀 Servidor Flask OCR iniciado en https://0.0.0.0:5001")
    app.run(
        host='0.0.0.0',
        port=5001,
        ssl_context=('cert.pem', 'key.pem'),
        debug=True
    )