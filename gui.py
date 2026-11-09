"""Interfaz de escritorio (pywebview): buscar transferencias de MP, elegirlas y facturarlas en ARCA.

Se abre a demanda (no corre en segundo plano). La decisión de qué facturar
siempre la toma la persona frente a la pantalla, a propósito. La UI vive en
gui.html; este archivo solo expone la lógica de Python al JS vía js_api.
"""
import datetime
import logging
import os
import threading
import webview

import rutas
import registro
import onboarding  # tiene que importarse primero: garantiza que config.py exista

import consultar_transferencias as mp
import comprobante
import facturar
import historial
import remitentes

registro.configurar("facturacion_arca")
log = logging.getLogger("facturacion_arca")

HTML_PATH = rutas.ruta_recurso("gui.html")
# Ícono propio de la app (comprobante con tilde, en la paleta de la interfaz).
# icon.ico es el logo de Beauty Biller y queda solo para esa marca.
ICON_PATH = rutas.ruta_recurso("icono_facturacion.ico")

# pywebview 6 expone las constantes de diálogo como enum (webview.FileDialog.OPEN);
# hasta la 5.3.2 eran constantes sueltas (webview.OPEN_DIALOG). Se aceptan las dos
# porque en macOS 10.15 (Catalina) y 11.0-11.2 hay que quedarse en la 5.3.2: desde
# la 5.4, pywebview llama a shouldPerformDownload() al decidir cada navegación, y
# ese método existe recién en macOS 11.3. En un Mac más viejo la llamada falla, el
# permiso de navegación nunca se responde y la ventana queda completamente en
# blanco, sin ningún error visible más que un aviso de PyObjC.
_dialogo = getattr(webview, "FileDialog", None)
DIALOGO_ABRIR = _dialogo.OPEN if _dialogo is not None else getattr(webview, "OPEN_DIALOG", 10)

TIPOS_ARCHIVO = {
    "crt": ("Certificado (*.crt;*.pem)",),
    "key": ("Clave privada (*.key;*.pem)",),
}

DIAS_POR_PERIODO = {
    "mes": 30,
    "3meses": 91,
    "6meses": 182,
    "anio": 365,
    "todo": None,
}

# Con este CUIT configurado, la interfaz se viste de "Beauty Biller" (paleta
# rosa, marca y textos propios del local de cejas y pestañas). Para cualquier
# otro usuario la app usa la estética sobria por defecto. Solo cambia lo
# visual — la lógica de facturación es exactamente la misma.
CUIT_TEMA_BEAUTY_BILLER = 27470709478

# Valores con los que arranca el formulario de datos del comprobante en PDF.
# La descripción queda vacía a propósito: depende de qué servicio dé cada
# persona, así que se pide la primera vez que se descarga un comprobante.
COMPROBANTE_POR_DEFECTO = {"condicion_venta": "Transferencia bancaria"}


def _tema_bb_activo():
    import config
    return getattr(config, "CUIT", None) == CUIT_TEMA_BEAUTY_BILLER


class Api:
    def __init__(self):
        self._candidatos = []

    def info_tema(self):
        return {"beauty_biller": _tema_bb_activo()}

    # --- Onboarding ---
    def estado_onboarding(self):
        return {"necesita_onboarding": onboarding.necesita_onboarding()}

    def estado_certificado(self):
        return onboarding.estado_certificado()

    def borrador_onboarding(self):
        return onboarding.cargar_borrador()

    def guardar_borrador(self, datos):
        try:
            onboarding.guardar_borrador(datos.get("cuit"), datos.get("pto_vta"), datos.get("alias"))
            return {"ok": True}
        except Exception as e:
            log.exception("Error guardando el borrador del asistente")
            return {"ok": False, "error": str(e)}

    def generar_certificado(self, cuit, alias):
        try:
            resultado = onboarding.generar_clave_y_csr(cuit, alias)
            log.info("Clave y CSR generados (onboarding)")
            return {"ok": True, **resultado}
        except Exception as e:
            log.exception("Error generando clave y CSR")
            return {"ok": False, "error": str(e)}

    def elegir_archivo(self, tipo):
        file_types = TIPOS_ARCHIVO.get(tipo, ())
        seleccion = webview.windows[0].create_file_dialog(
            DIALOGO_ABRIR, directory=rutas.carpeta_descargas(), file_types=file_types
        )
        if not seleccion:
            return {"ok": False}

        origen = seleccion[0]
        try:
            if tipo == "crt":
                onboarding.instalar_certificado(origen)
            else:
                onboarding.instalar_clave(origen)
        except Exception as e:
            log.exception("Error instalando archivo de tipo %s", tipo)
            return {"ok": False, "error": str(e)}

        log.info("Archivo de tipo %s instalado (onboarding)", tipo)
        return {"ok": True}

    def guardar_config_inicial(self, datos):
        try:
            onboarding.guardar_config(
                mp_access_token=datos.get("mp_access_token", ""),
                cuit=datos.get("cuit", ""),
                pto_vta=datos.get("pto_vta", ""),
            )
            log.info("config.py guardado (onboarding completado)")
            return {"ok": True}
        except Exception as e:
            log.exception("Error guardando config.py")
            return {"ok": False, "error": str(e)}

    def cerrar_app(self):
        # Cerrar la ventana desde adentro de una llamada del puente JS cuelga la
        # app: después de ejecutar este método, pywebview evalúa JavaScript en la
        # ventana para devolverle el resultado a la página y se queda esperando la
        # respuesta. Si la ventana ya se cerró, esa respuesta nunca llega y el
        # hilo queda bloqueado para siempre. Por eso se contesta primero y se
        # cierra un instante después, desde otro hilo.
        threading.Timer(0.2, webview.windows[0].destroy).start()

    def buscar_transferencias(self, dias):
        try:
            dias = int(dias)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Días inválido"}
        dias = max(1, dias)

        try:
            pagos = mp.obtener_transferencias(dias=dias)
            candidatos = mp.filtrar_candidatos(pagos)
            hist = historial.cargar_historial()
        except Exception as e:
            log.exception("Error buscando transferencias en Mercado Pago (dias=%s)", dias)
            return {"ok": False, "error": str(e)}

        for c in candidatos:
            reg = hist.get(str(c["id"]))
            c["ya_facturada"] = reg is not None
            c["cae_previo"] = reg.get("cae") if reg else None

        self._candidatos = candidatos
        log.info("Búsqueda de transferencias: dias=%s, encontradas=%s", dias, len(candidatos))
        return {"ok": True, "candidatos": candidatos}

    def facturar(self, ids):
        """Emite una Factura C por cada transferencia elegida, con la fecha del cobro.

        ARCA no acepta un comprobante con fecha anterior al último autorizado,
        así que se factura de la transferencia más vieja a la más nueva. Si la
        fecha de un cobro no se puede usar (más de 10 días de antigüedad, o
        anterior a una factura ya emitida), se usa la más cercana que ARCA
        acepta y se avisa en el resultado."""
        por_id = {str(c["id"]): c for c in self._candidatos}
        elegidas = sorted(
            (por_id[str(id_)] for id_ in ids if str(id_) in por_id),
            key=lambda c: c["fecha"],
        )

        # Se carga el historial una sola vez (ya_facturada() relee el JSON del
        # disco en cada llamada) y, si está dañado, no se factura nada.
        try:
            hist = historial.cargar_historial()
        except Exception as e:
            log.exception("Error leyendo el historial antes de facturar")
            return [{"id": id_, "ok": False, "error": str(e)} for id_ in ids]

        try:
            ultima_emitida = facturar.fecha_ultimo_comprobante()
        except Exception as e:
            log.exception("Error consultando a ARCA la fecha del último comprobante")
            return [{"id": id_, "ok": False, "error": [str(e)]} for id_ in ids]

        resultados = []
        for c in elegidas:
            id_ = c["id"]
            if str(id_) in hist:
                resultados.append({"id": id_, "ok": False, "error": ["Ya estaba facturada"]})
                continue

            fecha_cobro = datetime.date.fromisoformat(c["fecha"])
            fecha, motivo = facturar.fecha_valida(fecha_cobro, facturar.CONCEPTO_SERVICIOS, ultima_emitida)
            try:
                resultado = facturar.emitir_factura_c(importe=c["monto"], fecha=fecha)
            except Exception as e:
                log.exception("Error emitiendo factura para transferencia %s", id_)
                resultado = {"ok": False, "error": str(e)}

            if resultado.get("ok"):
                ultima_emitida = fecha
                historial.registrar_factura(c["id"], c, resultado)
                if motivo:
                    resultado["aviso"] = f"Con fecha {fecha.strftime('%d/%m')}: {motivo}."
                log.info("Factura emitida: monto=%s fecha=%s cae=%s numero=%s",
                         c["monto"], fecha.isoformat(), resultado.get("cae"), resultado.get("numero"))
            else:
                log.warning("Factura rechazada para transferencia %s: %s", id_, resultado.get("error"))
            resultado["id"] = id_
            resultados.append(resultado)

        return resultados

    def listar_historial(self, periodo="mes"):
        dias = DIAS_POR_PERIODO.get(periodo, DIAS_POR_PERIODO["mes"])
        desde = (datetime.date.today() - datetime.timedelta(days=dias)) if dias else None

        try:
            registros = historial.listar_facturas(desde=desde)
        except Exception as e:
            log.exception("Error leyendo el historial local")
            return {"registros": [], "total": 0, "error": str(e)}

        total = round(sum(r.get("monto") or 0 for r in registros), 2)
        return {"registros": registros, "total": total}

    def consultar_historial_arca(self, periodo="mes"):
        """Reconstruye el historial consultando directamente a ARCA (WSFEv1) en
        vez de leer historial_facturas.json. Solo se llama cuando el usuario
        toca el botón "Consultar desde ARCA" — nunca automáticamente."""
        dias = DIAS_POR_PERIODO.get(periodo, DIAS_POR_PERIODO["mes"])
        desde = (datetime.date.today() - datetime.timedelta(days=dias)) if dias else None

        try:
            registros = facturar.consultar_facturas_arca(desde=desde)
        except Exception as e:
            log.exception("Error consultando historial directo a ARCA")
            return {"ok": False, "error": str(e)}

        total = round(sum(r.get("monto") or 0 for r in registros), 2)
        log.info("Consulta de historial a ARCA: periodo=%s, encontradas=%s", periodo, len(registros))
        return {"ok": True, "registros": registros, "total": total}


    # --- Remitentes ocultos ---
    def remitentes_ocultos(self):
        return {"ok": True, "lista": remitentes.cargar()}

    def guardar_remitentes_ocultos(self, lista):
        try:
            lista = remitentes.guardar(lista)
        except Exception as e:
            log.exception("Error guardando los remitentes ocultos")
            return {"ok": False, "error": str(e)}
        log.info("Remitentes ocultos guardados: %s", len(lista))
        return {"ok": True, "lista": lista}

    # --- Comprobante en PDF ---
    def datos_emisor(self):
        """Datos del emisor para el comprobante (con los valores por defecto de esta app)."""
        try:
            return {"ok": True, "datos": comprobante.cargar_datos_emisor(COMPROBANTE_POR_DEFECTO)}
        except Exception as e:
            log.exception("Error leyendo los datos del emisor")
            return {"ok": False, "error": str(e)}

    def guardar_datos_emisor(self, datos):
        try:
            comprobante.guardar_datos_emisor(datos or {})
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("Error guardando los datos del emisor")
            return {"ok": False, "error": str(e)}
        log.info("Datos del emisor para el comprobante guardados")
        return {"ok": True}

    def descargar_comprobante(self, id_registro):
        """Genera el PDF de una factura del historial y lo abre con el visor de la compu."""
        try:
            ruta = comprobante.exportar(id_registro, por_defecto=COMPROBANTE_POR_DEFECTO)
        except comprobante.FaltanDatosEmisor:
            return {"ok": False, "faltan_datos_emisor": True}
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            log.exception("Error generando el comprobante de %s", id_registro)
            return {"ok": False, "error": str(e)}

        # Si no se puede abrir solo (no hay visor de PDF configurado), el archivo
        # igual quedó guardado: no es motivo para avisar un error.
        try:
            comprobante.abrir(ruta)
        except Exception:
            log.warning("No se pudo abrir el comprobante automáticamente: %s", ruta, exc_info=True)
        log.info("Comprobante generado: %s", os.path.basename(ruta))
        return {"ok": True, "ruta": ruta, "archivo": os.path.basename(ruta)}


if __name__ == "__main__":
    tema_bb = _tema_bb_activo()
    log.info("App iniciada (tema=%s)", "beauty-biller" if tema_bb else "sobrio")
    webview.create_window(
        "Beauty Biller" if tema_bb else "Facturación ARCA",
        HTML_PATH,
        js_api=Api(),
        width=900,
        height=640,
        min_size=(680, 480),
        background_color="#FDEEF3" if tema_bb else "#F4F6F9",
    )
    webview.start(icon=ICON_PATH)
