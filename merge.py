import hashlib
import os
import re
import sys
import unicodedata
from collections import Counter

import requests

# Las URLs vienen de secrets de GitHub (variables de entorno), nunca del codigo.
URL = os.environ.get("LISTA_URL", "").strip()                # Dropbox (secret)
PLANTILLA_URL = os.environ.get("PLANTILLA_URL", "").strip()  # Pastebin (secret)
URL_ALTERNATIVA = os.environ.get("LISTA_ALT_URL", "").strip()
EPG_URL = os.environ.get("EPG_URL", "").strip()

GRUPO_ALTERNATIVA = "Movistar Alternativa"

GRUPOS_PRIORITARIOS = {
    "movistar deportes fairplay",
}
PREFIJO_GRUPO_PRIORITARIO = "00 ⭐ "

# True: el canal de Dropbox tambien debe coincidir en categoria con el pastebin
# False: coincide solo por nombre
MATCH_GRUPO = True


# ---------- utilidades ----------

def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", texto.casefold())


def atributo(extinf, nombre):
    m = re.search(nombre + r'="([^"]*)"', extinf, re.IGNORECASE)
    return m.group(1).strip() if m else None


def nombre_canal(extinf):
    return extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""


def obtener_grupo(extinf):
    return atributo(extinf, "group-title")


def norm_grupo(grupo):
    if not grupo:
        return None
    return normalizar(grupo.replace(PREFIJO_GRUPO_PRIORITARIO, "")) or None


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


def descargar_lineas(url, etiqueta="lista"):
    # No se imprime la URL
    print("Descargando " + etiqueta + "...")
    respuesta = requests.get(url, timeout=30)
    respuesta.raise_for_status()
    texto = respuesta.text
    print("Bytes descargados: " + str(len(texto)))
    lineas = texto.splitlines()
    if lineas and lineas[0].lstrip("\ufeff").startswith("#EXTM3U"):
        lineas = lineas[1:]
    return lineas


# ---------- plantilla (pastebin) ----------

def leer_plantilla(lineas):
    """Devuelve [(nombre_norm, grupo_norm_o_None, nombre)] en el orden de la plantilla."""
    entradas = []
    hay_extinf = any(l.strip().startswith("#EXTINF") for l in lineas)

    for linea in lineas:
        linea = linea.strip()
        if not linea:
            continue
        if hay_extinf:
            if linea.startswith("#EXTINF"):
                nombre = nombre_canal(linea)
                entradas.append(
                    (normalizar(nombre), norm_grupo(obtener_grupo(linea)), nombre)
                )
        else:
            # Lista de nombres plana
            if linea.startswith("#") or linea.lower().startswith("http"):
                continue
            entradas.append((normalizar(linea), None, linea))
    return entradas


# ---------- lista principal (dropbox) ----------

def leer_bloques(lineas):
    """Agrupa cada #EXTINF con sus lineas siguientes (opciones, URL...)."""
    bloques = []
    actual = None
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith("#EXTGRP"):
            continue
        if linea.startswith("#EXTINF"):
            actual = [linea, []]
            bloques.append(actual)
        elif actual is not None:
            actual[1].append(linea)
    return bloques


def procesar(lineas_lista, entradas_plantilla):
    bloques = leer_bloques(lineas_lista)

    # indice: nombre normalizado -> posiciones de bloques
    indice = {}
    for i, (extinf, _) in enumerate(bloques):
        indice.setdefault(normalizar(nombre_canal(extinf)), []).append(i)

    contador = Counter()
    prioritarios, normales = [], []
    usados = set()
    sin_coincidencia = []

    for nombre_n, grupo_n, nombre in entradas_plantilla:
        posiciones = []
        if nombre_n:
            for i in indice.get(nombre_n, []):
                if i in usados:
                    continue
                if MATCH_GRUPO and grupo_n:
                    if norm_grupo(obtener_grupo(bloques[i][0])) != grupo_n:
                        continue
                posiciones.append(i)

        if not posiciones:
            sin_coincidencia.append(nombre)
            continue

        for i in posiciones:
            usados.add(i)
            extinf, resto = bloques[i]
            grupo = obtener_grupo(extinf) or "Sin grupo"

            if grupo.casefold() in GRUPOS_PRIORITARIOS:
                extinf = poner_prefijo(extinf, grupo)
                destino = prioritarios
            else:
                destino = normales

            contador[obtener_grupo(extinf) or "Sin grupo"] += 1
            destino.append(extinf)
            destino.extend(resto)

    return prioritarios, normales, contador, sin_coincidencia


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
    if not PLANTILLA_URL:
        sys.exit("Falta configuracion (PLANTILLA_URL)")

    try:
        lineas = descargar_lineas(URL, "lista principal")
    except requests.RequestException as e:
        # Solo el tipo de error: el mensaje de requests contiene la URL
        sys.exit("Error descargando la lista principal: " + type(e).__name__)

    if not any(l.strip().startswith("#EXTINF") for l in lineas):
        sys.exit("La lista principal no parece una M3U (¿Dropbox devuelve HTML? prueba dl=1)")

    try:
        lineas_plantilla = descargar_lineas(PLANTILLA_URL, "plantilla")
    except requests.RequestException as e:
        sys.exit("Error descargando la plantilla: " + type(e).__name__)

    entradas = leer_plantilla(lineas_plantilla)
    print("Entradas en la plantilla: " + str(len(entradas)))
    if not entradas:
        sys.exit("La plantilla esta vacia o no se pudo interpretar")

    prioritarios, normales, contador, sin_coincidencia = procesar(lineas, entradas)

    if sin_coincidencia:
        print("AVISO: " + str(len(sin_coincidencia)) + " entradas de la plantilla sin coincidencia:")
        for n in sin_coincidencia[:30]:
            print("  - " + n)

    alternativos = []
    if URL_ALTERNATIVA:
        try:
            lineas_alt = descargar_lineas(URL_ALTERNATIVA, "lista alternativa")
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
