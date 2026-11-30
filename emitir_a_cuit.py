"""Emite una Factura C a un CUIT (p. ej. una empresa) y arma su PDF con el
mismo formato que el de "Comprobantes en línea" de ARCA (original, duplicado
y triplicado, con el QR de la RG 4892).

Pensado para correr sin la GUI, por ejemplo desde una tarea programada en la
nube: no usa config.py. El certificado y la clave salen de las variables de
entorno ARCA_CERT y ARCA_KEY (el contenido de cada archivo en base64).

Uso:
    python emitir_a_cuit.py datos.json salida.pdf [--prueba]

--prueba: se autentica y consulta ARCA pero NO emite; arma el PDF con un CAE
ficticio para revisar el diseño. Ojo: deja un ticket de WSAA vigente por 12 h,
así que una emisión real desde OTRA máquina en ese lapso falla con
"alreadyAuthenticated".

Si la última factura del punto de venta ya es esta misma (mismo CUIT, importe
y período), no emite otra: reutiliza esa y solo rearma el PDF. Así, correrlo
dos veces no factura dos veces.

datos.json:
{
  "fecha": "2026-11-30", "desde": "2026-11-16", "hasta": "2026-11-29", "vto_pago": "2026-12-04",
  "importe": 220000, "concepto": "Servicios prestados en ...",
  "condicion_venta": "Transferencia Bancaria",
  "emisor": {"cuit": 20111111112, "pto_vta": 2, "razon_social": "...", "domicilio": "...",
             "cond_iva": "Responsable Monotributo", "iibb": "Exento", "inicio_actividades": "01/07/2023"},
  "receptor": {"cuit": 30711111112, "razon_social": "...", "domicilio": "...",
               "cond_iva": "IVA Responsable Inscripto", "cond_iva_id": 1}
}
Imprime un JSON: {"ok", "numero", "pto_vta", "cae", "vencimiento_cae", "reutilizada", "pdf"} o {"ok": false, "error"}.
"""
import base64
import datetime
import json
import os
import sys
import tempfile
import types

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

DOC_CUIT = 80


def _config_desde_entorno(cuit, pto_vta):
    """login.py y facturar.py leen `config`; acá se arma en memoria con el
    certificado y la clave escritos a una carpeta temporal privada."""
    carpeta = tempfile.mkdtemp()
    cfg = types.ModuleType("config")
    cfg.CUIT, cfg.PTO_VTA = cuit, pto_vta
    for var, attr in (("ARCA_CERT", "CERT_PATH"), ("ARCA_KEY", "KEY_PATH")):
        valor = os.environ.get(var)
        if not valor:
            raise RuntimeError(f"Falta la variable de entorno {var}.")
        ruta = os.path.join(carpeta, attr.lower())
        with open(ruta, "wb") as f:
            f.write(base64.b64decode(valor))
        setattr(cfg, attr, ruta)  # absoluta: rutas.ruta_datos() la deja tal cual
    sys.modules["config"] = cfg


def _fecha(s):
    return datetime.date.fromisoformat(s)


def _ultima_factura(cuit, pto_vta):
    import facturar
    import login
    creds = login.obtener_credenciales_validas()
    auth = {"Token": creds["token"], "Sign": creds["sign"], "Cuit": cuit}
    client = facturar.cliente_wsfe()
    ultimo = client.service.FECompUltimoAutorizado(Auth=auth, PtoVta=pto_vta, CbteTipo=facturar.CBTE_TIPO)
    errores = facturar._errores_arca(ultimo)
    if errores:
        raise RuntimeError("ARCA devolvió un error: " + "; ".join(errores))
    if not ultimo.CbteNro:
        return 0, None
    r = client.service.FECompConsultar(
        Auth=auth, FeCompConsReq={"CbteTipo": facturar.CBTE_TIPO, "CbteNro": ultimo.CbteNro, "PtoVta": pto_vta})
    return ultimo.CbteNro, r.ResultGet


def emitir(d, prueba=False):
    em, rec = d["emisor"], d["receptor"]
    _config_desde_entorno(int(em["cuit"]), int(em["pto_vta"]))
    import facturar

    desde, hasta = _fecha(d["desde"]), _fecha(d["hasta"])
    nro, ultima = _ultima_factura(int(em["cuit"]), int(em["pto_vta"]))
    if ultima is not None and (
        int(ultima.DocNro) == int(rec["cuit"])
        and float(ultima.ImpTotal) == float(d["importe"])
        and ultima.FchServDesde == desde.strftime("%Y%m%d")
        and ultima.FchServHasta == hasta.strftime("%Y%m%d")
    ):
        return {"ok": True, "numero": nro, "pto_vta": int(em["pto_vta"]), "cae": ultima.CodAutorizacion,
                "vencimiento_cae": ultima.FchVto, "fecha_emision": ultima.CbteFch, "reutilizada": True}

    if prueba:
        return {"ok": True, "numero": nro + 1, "pto_vta": int(em["pto_vta"]), "cae": "00000000000000",
                "vencimiento_cae": _fecha(d["fecha"]).strftime("%Y%m%d"),
                "fecha_emision": _fecha(d["fecha"]).strftime("%Y%m%d"), "reutilizada": False, "prueba": True}

    r = facturar.emitir_factura_c(
        importe=d["importe"], fecha=_fecha(d["fecha"]), doc_tipo=DOC_CUIT, doc_nro=int(rec["cuit"]),
        cond_iva_receptor=int(rec["cond_iva_id"]), serv_desde=desde, serv_hasta=hasta,
        vto_pago=_fecha(d["vto_pago"]))
    if r["ok"]:
        r["reutilizada"] = False
    return r


# --- PDF ---------------------------------------------------------------------
# Coordenadas medidas sobre un PDF real de Comprobantes en línea (A4, puntos,
# medidas desde arriba como las da el PDF original).
H = A4[1]


def _monto(x):
    return f"{float(x):.2f}".replace(".", ",")


def _dmy(yyyymmdd):
    return f"{yyyymmdd[6:8]}/{yyyymmdd[4:6]}/{yyyymmdd[0:4]}"


def _qr_url(d, c):
    importe = float(d["importe"])
    datos = {
        "ver": 1, "fecha": f"{c['fecha_emision'][:4]}-{c['fecha_emision'][4:6]}-{c['fecha_emision'][6:]}",
        "cuit": int(d["emisor"]["cuit"]), "ptoVta": int(c["pto_vta"]), "tipoCmp": 11, "nroCmp": int(c["numero"]),
        "importe": int(importe) if importe.is_integer() else importe, "moneda": "PES", "ctz": 1,
        "tipoDocRec": DOC_CUIT, "nroDocRec": int(d["receptor"]["cuit"]), "tipoCodAut": "E", "codAut": int(c["cae"]),
    }
    p = base64.b64encode(json.dumps(datos, separators=(",", ":")).encode()).decode()
    return "https://www.arca.gob.ar/fe/qr/?p=" + p


def _pagina(cv, d, c, copia):
    em, rec = d["emisor"], d["receptor"]

    def txt(x, top, s, size=9, bold=False, font=None, align="left"):
        cv.setFont(font or ("Helvetica-Bold" if bold else "Helvetica"), size)
        y = H - top - size * 0.9
        {"left": cv.drawString, "right": cv.drawRightString, "center": cv.drawCentredString}[align](x, y, str(s))

    def caja(top, bottom, lw, x0=15, x1=581, gris=False):
        cv.setLineWidth(lw)
        cv.setFillGray(0.8 if gris else 1)
        cv.rect(x0, H - bottom, x1 - x0, bottom - top, stroke=1, fill=1)
        cv.setFillGray(0)

    def linea(x0, top0, x1, top1, lw=0.25):
        cv.setLineWidth(lw)
        cv.line(x0, H - top0, x1, H - top1)

    # Encabezado
    caja(23, 169, 0.25)
    txt(298, 31.2, copia, 14, True, align="center")
    linea(15, 50.5, 581, 50.5)
    linea(298.5, 89, 298.5, 169)
    caja(51, 92, 0.5, 275, 322)
    txt(298.5, 54.9, "C", 24, True, align="center")
    txt(298.5, 79.7, "COD. 011", 8, True, align="center")
    txt(145, 69.4, em["razon_social"], 10, True, align="center")
    txt(341, 63.1, "FACTURA", 18, True)

    txt(21, 109.5, "Razón Social:", bold=True)
    txt(84, 109.5, em["razon_social"])
    txt(21, 133.5, "Domicilio Comercial:", bold=True)
    for i, l in enumerate(simpleSplit(em["domicilio"], "Helvetica", 9, 175)[:3]):
        txt(116, 133.5 + i * 10.3, l)
    txt(21, 158.3, "Condición frente al IVA:", bold=True)
    txt(131, 158.3, em["cond_iva"], bold=True)

    txt(341, 92.1, "Punto de Venta:", bold=True)
    txt(417, 92.1, f"{int(c['pto_vta']):05d}", 10, True)
    txt(461, 92.1, "Comp. Nro:", bold=True)
    txt(517, 92.1, f"{int(c['numero']):08d}", 10, True)
    txt(341, 108.3, "Fecha de Emisión:", bold=True)
    txt(428, 107.6, _dmy(c["fecha_emision"]), 10, True)
    txt(341, 131.3, "CUIT:", bold=True)
    txt(369, 131.3, em["cuit"])
    txt(341, 143.3, "Ingresos Brutos:", bold=True)
    txt(419, 143.3, em["iibb"])
    txt(341, 155.3, "Fecha de Inicio de Actividades:", bold=True)
    txt(486, 155.3, em["inicio_actividades"])

    # Período
    caja(170, 192, 0.25)
    txt(21, 177.4, "Período Facturado Desde:", 10, True)
    txt(159, 177.4, _dmy(d["desde"].replace("-", "")), 10)
    txt(232.4, 177.4, "Hasta:", 10, True)
    txt(265, 177.4, _dmy(d["hasta"].replace("-", "")), 10)
    txt(363.1, 177.4, "Fecha de Vto. para el pago:", 10, True)
    txt(495, 177.4, _dmy(d["vto_pago"].replace("-", "")), 10)

    # Receptor
    caja(194, 256, 0.5)
    txt(21, 197.5, "CUIT:", bold=True)
    txt(47.5, 197.5, rec["cuit"])
    txt(222.3, 197.3, "Apellido y Nombre / Razón Social:", 8, True)
    txt(353, 197.3, rec["razon_social"], 8)
    txt(21, 214.3, "Condición frente al IVA:", 8, True)
    txt(131, 214.3, rec["cond_iva"], 8)
    txt(312.4, 214.3, "Domicilio:", 8, True)
    txt(353, 214.3, rec["domicilio"], 8)
    txt(21, 234.3, "Condición de venta:", 8, True)
    txt(113, 234.3, d["condicion_venta"], 8)

    # Detalle
    bordes = [15, 55, 196, 261, 303, 384, 416, 488, 581]
    for x0, x1 in zip(bordes, bordes[1:]):
        caja(258, 276, 0.25, x0, x1, gris=True)
    for x, s, size in ((19, "Código", 8), (60, "Producto / Servicio", 8), (211.4, "Cantidad", 8),
                       (263.6, "U. Medida", 8)):
        txt(x, 263.7, s, size, True)
    for x, s in ((324.1, "Precio Unit."), (387, "% Bonif"), (434.4, "Imp. Bonif."), (520.5, "Subtotal")):
        txt(x, 264.1, s, 7, True)
    for i, l in enumerate(simpleSplit(d["concepto"], "Helvetica", 8, 138)):
        txt(57, 281.1 + i * 9.2, l, 8)
    txt(259, 282.7, "1,00", 8, align="right")
    txt(268.3, 283.1, "unidades", 7)
    txt(382, 282.7, _monto(d["importe"]), 8, align="right")
    txt(407.8, 282.7, "0,00", 8, align="right")
    txt(487, 282.7, "0,00", 8, align="right")
    txt(579, 282.7, _monto(d["importe"]), 8, align="right")

    # Totales
    caja(517, 611, 1)
    txt(491, 554.5, "Subtotal: $", bold=True, align="right")
    txt(573, 554.5, _monto(d["importe"]), bold=True, align="right")
    txt(491, 572.5, "Importe Otros Tributos: $", bold=True, align="right")
    txt(573, 572.5, "0,00", bold=True, align="right")
    txt(491, 590.6, "Importe Total: $", 10, True, align="right")
    txt(573, 590.6, _monto(d["importe"]), 10, True, align="right")

    # Pie: QR, CAE
    qr = QrCodeWidget(_qr_url(d, c), barBorder=0)
    x0, y0, x1, y1 = qr.getBounds()
    dib = Drawing(80, 80, transform=[80 / (x1 - x0), 0, 0, 80 / (y1 - y0), 0, 0])
    dib.add(qr)
    renderPDF.draw(dib, cv, 20, H - 733)
    txt(294.7, 649.4, "Pág. 1/1", 10, True, align="center")
    txt(473, 646.6, "CAE N°:", 10, True, align="right")
    txt(478, 646.6, c["cae"], 10)
    txt(473, 661.6, "Fecha de Vto. de CAE:", 10, True, align="right")
    txt(478, 661.6, _dmy(c["vencimiento_cae"]), 10)
    txt(113, 688.5, "Comprobante Autorizado", 9, font="Helvetica-BoldOblique")
    txt(113, 708, "Esta Agencia no se responsabiliza por los datos ingresados en el detalle de la operación",
        6, font="Helvetica-BoldOblique")


def generar_pdf(d, comprobante, ruta):
    cv = canvas.Canvas(ruta, pagesize=A4)
    cv.setTitle(f"Factura C {int(comprobante['pto_vta']):05d}-{int(comprobante['numero']):08d}")
    for copia in ("ORIGINAL", "DUPLICADO", "TRIPLICADO"):
        _pagina(cv, d, comprobante, copia)
        cv.showPage()
    cv.save()


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        d = json.load(f)
    try:
        r = emitir(d, prueba="--prueba" in argv)
        if r["ok"]:
            generar_pdf(d, r, argv[2])
            r["pdf"] = os.path.abspath(argv[2])
    except Exception as e:  # el JSON de salida lo lee una tarea automática: siempre responder algo
        r = {"ok": False, "error": [f"{type(e).__name__}: {e}"]}
    print(json.dumps(r, ensure_ascii=False, default=str))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
