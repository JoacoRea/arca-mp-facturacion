"""Remitentes que no se quieren ver en la lista de transferencias.

La cuenta de Mercado Pago suele mezclar cobros de turnos con transferencias
que nunca se facturan (la misma persona pasando plata desde otra cuenta, un
familiar). Los mails que se guardan acá no aparecen más al buscar. Es solo un
filtro visual: no cambia qué se puede facturar ni toca el historial.
"""
import json
import os

import rutas

REMITENTES_PATH = rutas.ruta_datos("remitentes_ocultos.json")


def normalizar(remitentes):
    """Minúsculas, sin espacios, sin vacíos ni repetidos, en el orden en que vinieron."""
    vistos = []
    for r in remitentes or []:
        r = str(r or "").strip().lower()
        if r and r not in vistos:
            vistos.append(r)
    return vistos


def cargar():
    if not os.path.exists(REMITENTES_PATH):
        return []
    try:
        with open(REMITENTES_PATH, encoding="utf-8") as f:
            return normalizar(json.load(f))
    except (OSError, ValueError, TypeError):
        # Si el archivo se dañó, mejor mostrar todo que cortar la búsqueda: lo
        # peor que pasa es ver de nuevo transferencias que estaban ocultas.
        return []


def guardar(remitentes):
    lista = normalizar(remitentes)
    temporal = REMITENTES_PATH + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(lista, f, ensure_ascii=False, indent=2)
    os.replace(temporal, REMITENTES_PATH)
    return lista
