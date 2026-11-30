"""Chequeo rápido del QR (RG 4892) y del PDF. Correr: python test_emitir_a_cuit.py"""
import base64
import json
import os
import tempfile

import emitir_a_cuit as e

D = {
    "fecha": "2026-11-30", "desde": "2026-11-16", "hasta": "2026-11-29", "vto_pago": "2026-12-04",
    "importe": 220000, "concepto": "Servicios prestados los dias 21 y 27 de Noviembre",
    "condicion_venta": "Transferencia Bancaria",
    "emisor": {"cuit": 20111111112, "pto_vta": 2, "razon_social": "PEREZ JUAN", "domicilio": "Calle Falsa 123 - CABA",
               "cond_iva": "Responsable Monotributo", "iibb": "Exento", "inicio_actividades": "01/01/2020"},
    "receptor": {"cuit": 30711111112, "razon_social": "EMPRESA SRL", "domicilio": "Av. Siempreviva 742",
                 "cond_iva": "IVA Responsable Inscripto", "cond_iva_id": 1},
}
C = {"numero": 7, "pto_vta": 2, "cae": "86485263829000", "vencimiento_cae": "20261210", "fecha_emision": "20261130"}


def test_qr():
    url = e._qr_url(D, C)
    assert url.startswith("https://www.arca.gob.ar/fe/qr/?p=")
    assert json.loads(base64.b64decode(url.split("p=")[1])) == {
        "ver": 1, "fecha": "2026-11-30", "cuit": 20111111112, "ptoVta": 2, "tipoCmp": 11, "nroCmp": 7,
        "importe": 220000, "moneda": "PES", "ctz": 1, "tipoDocRec": 80, "nroDocRec": 30711111112,
        "tipoCodAut": "E", "codAut": 86485263829000,
    }


def test_pdf():
    ruta = os.path.join(tempfile.mkdtemp(), "f.pdf")
    e.generar_pdf(D, C, ruta)
    with open(ruta, "rb") as f:
        assert f.read(5) == b"%PDF-"


if __name__ == "__main__":
    test_qr()
    test_pdf()
    print("ok")
