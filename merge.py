import hashlib
import os
import re
import sys
from collections import Counter

import requests

# Las URLs vienen de secrets de GitHub (variables de entorno), nunca del codigo.
URL = os.environ.get("LISTA_URL", "").strip()
URL_ALTERNATIVA = os.environ.get("LISTA_ALT_URL", "").strip()
EPG_URL = os.environ.get("EPG_URL", "").strip()

GRUPO_ALTERNATIVA = "Movistar Alternativa"

CATEGORIAS = {
    "movistar deportes fairplay",
    "dazn hls",
    "movistar deportes playready",
    "dazn",
}

GRUPOS_PRIORITARIOS = {
    "movistar deportes fairplay",
}
PREFIJO_GRUPO_PRIORITARIO = "00 ⭐ "


def obtener_grupo(extinf):
    m = re.search(r'group-title="([^"]*)"', extinf, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return None


def poner_prefijo(extinf, grupo):
    nuevo = PREFIJO_GRUPO_PRIORITARIO + grupo
    return re.sub(
        r'group-title="[^"]*"',
        lambda m: 'group-title="' + nuevo + '"',
        extinf,
        count=1,
        flags=re.IGNORECASE,
    )


def forzar_grupo(extinf, grupo):
    """Cambia el group-title del canal; si no tiene, lo añade."""
    if re.search(r'group-title="[^"]*"', extinf, re.IGNORECASE):
        return re.sub(
            r'group-title="[^"]*"',
            lambda m: 'group-title="' + grupo + '"',
            extinf,
            count=1,
            flags=re.IGNORECASE,
        )
    return re.sub(
        r"^(#EXTINF:\S+)",
        lambda m: m.group(1) + ' group-title="' + grupo + '"',
        extinf,
        count=1,
        flags=re.IGNORECASE,
    )


def descargar_lineas(url):
    # No se imprime la URL
    print("Descargando lista...")
    respuesta = requests.get(url, timeout=30)
    respuesta.raise_for_status()
    texto = respuesta.text
    print("Bytes descargados: " + str(len(texto)))
    lineas = texto.splitlines()
    if lineas and lineas[0].lstrip("\ufeff").startswith("#EXTM3U"):
        lineas = lineas[1:]
    return lineas


def procesar(lineas):
    contador = Counter()
    prioritarios = []
    normales = []
    destino = normales
    omitir = True

    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if linea.startswith("#EXTGRP"):
            continue

        if linea.startswith("#EXTINF"):
            grupo = obtener_grupo(linea)
            if grupo is None or grupo.casefold() not in CATEGORIAS:
                omitir = True
                continue

            omitir = False
            if grupo.casefold() in GRUPOS_PRIORITARIOS:
                linea = poner_prefijo(linea, grupo)
                destino = prioritarios
            else:
                destino = normales
            contador[obtener_grupo(linea)] += 1

        if not omitir:
            destino.append(linea)

    return prioritarios, normales, contador


def procesar_alternativa(lineas, grupo_destino):
    """Todos los canales de la lista van al grupo indicado."""
    canales = []
    total = 0

    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if linea.startswith("#EXTGRP"):
            continue

        if linea.startswith("#EXTINF"):
            linea = forzar_grupo(linea, grupo_destino)
            total += 1

        canales.append(linea)

    return canales, total


def main():
    if not URL:
        sys.exit("Falta configuracion (LISTA_URL)")

    try:
        lineas = descargar_lineas(URL)
    except requests.RequestException as e:
        # Solo el tipo de error: el mensaje de requests contiene la URL
        sys.exit("Error descargando la lista principal: " + type(e).__name__)

    prioritarios, normales, contador = procesar(lineas)

    alternativos = []
    if URL_ALTERNATIVA:
        try:
            lineas_alt = descargar_lineas(URL_ALTERNATIVA)
            alternativos, total_alt = procesar_alternativa(lineas_alt, GRUPO_ALTERNATIVA)
            contador[GRUPO_ALTERNATIVA] += total_alt
        except requests.RequestException as e:
            print("AVISO: no se pudo descargar la lista alternativa: " + type(e).__name__)
    else:
        print("AVISO: LISTA_ALT_URL no configurada, se omite la lista alternativa")

    cabecera = "#EXTM3U"
    if EPG_URL:
        cabecera += ' url-tvg="' + EPG_URL + '"'
    else:
        print("AVISO: EPG_URL no configurada, la lista se genera sin EPG")

    contenido = "\n".join([cabecera] + prioritarios + normales + alternativos) + "\n"
    md5 = hashlib.md5(contenido.encode("utf-8")).hexdigest()

    with open("lista.m3u", "w", encoding="utf-8") as f:
        f.write(contenido)

    print()
    print("=" * 60)
    for categoria, total in sorted(contador.items()):
        print(categoria + ": " + str(total))
    print("Canales procesados: " + str(sum(contador.values())))
    print("MD5: " + md5)
    print("lista.m3u creada correctamente")
    print("=" * 60)


main()
