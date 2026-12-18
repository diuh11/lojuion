import hashlib
import os
import re
import sys
import unicodedata
from collections import Counter

import requests

# Las URLs vienen de secrets de GitHub (variables de entorno), nunca del codigo.
URL = os.environ.get("LISTA_URL", "").strip()  # Dropbox (secret)
URL_ALTERNATIVA = os.environ.get("LISTA_ALT_URL", "").strip()
EPG_URL = os.environ.get("EPG_URL", "").strip()

GRUPO_ALTERNATIVA = "Movistar Alternativa"

# Solo se cogen canales de estas 4 categorias (sin distinguir mayusculas)
CATEGORIAS = {
    "movistar fairplay",
    "movistar esencial",
    "dazn",
    "dazn hls",
}

GRUPOS_PRIORITARIOS = {
    "movistar fairplay",
}
PREFIJO_GRUPO_PRIORITARIO = "00 ⭐ "

# Solo se cogen los canales cuyo nombre este en esta lista
CANALES_DEPORTES = [
    "Movistar Plus",
    "M+ Vamos",
    "M+ Vamos 2",
    "M+ Vamos 3",
    "Primera Federación",
    "M+ LaLiga",
    "M+ LaLiga 2",
    "M+ LaLiga 3",
    "M+ LaLiga 4",
    "LaLiga TV Hypermotion",
    "LaLiga TV Hypermotion 2",
    "LaLiga TV Hypermotion 3",
    "M+ Liga de Campeones",
    "M+ Liga de Campeones 2",
    "M+ Liga de Campeones 3",
    "M+ Liga de Campeones 4",
    "M+ Liga de Campeones 5",
    "M+ Deportes",
    "M+ Deportes 2",
    "M+ Deportes 3",
    "M+ Deportes 4",
    "M+ Deportes 5",
    "M+ Deportes 6",
    "M+ Deportes 7",
    "M+ Deportes 8",
    "M+ Baloncesto",
    "M+ Baloncesto 2",
    "M+ Baloncesto 3",
    "M+ Golf",
    "M+ Golf 2",
    "GOL",
    "Teledeporte",
    "Real Madrid TV",
    "DAZN",
    "DAZN 1",
    "DAZN 2",
    "DAZN 3",
    "DAZN 4",
    "DAZN LaLiga",
    "DAZN LaLiga 2",
    "DAZN LaLiga 4",
    "DAZN F1",
    "DAZN MotoGP",
    "DAZN Baloncesto",
    "DAZN Baloncesto 2",
    "DAZN Baloncesto 3",
    "DAZN Fast",
    "DAZN Combat",
    "LaLiga TV Bar",
    "Hypermotion (DAZN)",
    "1 Federación",
    "NFL Network",
    "Rally TV",
    "Red Bull TV",
    "Eurosport",
    "Eurosport 1",
    "Eurosport 2",
]

# Ademas, entra cualquier canal de las 4 categorias cuyo nombre contenga
# alguna de estas palabras, aunque no este en la lista de arriba
PALABRAS_PERMITIDAS = ["dazn"]


# ---------- utilidades ----------

def normalizar_canal(nombre):
    """Compara nombres ignorando mayusculas, tildes, simbolos, calidad (HD, FHD...)
    y tratando 'Movistar' igual que 'M+'."""
    n = nombre.casefold()
    n = re.sub(r"\b(fhd|uhd|hd|sd|4k|1080p?|720p?)\b", " ", n)
    n = n.replace("movistar", "m")
    n = unicodedata.normalize("NFKD", n)
    n = "".join(c for c in n if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", n)


NOMBRES_PERMITIDOS = {normalizar_canal(n) for n in CANALES_DEPORTES}
CLAVES_PERMITIDAS = [normalizar_canal(p) for p in PALABRAS_PERMITIDAS]


def canal_permitido(nombre):
    n = normalizar_canal(nombre)
    return n in NOMBRES_PERMITIDOS or any(c in n for c in CLAVES_PERMITIDAS)


def atributo(extinf, nombre):
    m = re.search(nombre + r'="([^"]*)"', extinf, re.IGNORECASE)
    return m.group(1).strip() if m else None


def nombre_canal(extinf):
    return extinf.rsplit(",", 1)[-1].strip() if "," in extinf else ""


def obtener_grupo(extinf):
    return atributo(extinf, "group-title")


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


def procesar(lineas):
    contador = Counter()
    prioritarios, normales = [], []
    descartados = []  # canales de las 4 categorias que no estan en la lista de deportes

    for extinf, resto in leer_bloques(lineas):
        grupo = obtener_grupo(extinf)
        if grupo is None or grupo.casefold() not in CATEGORIAS:
            continue

        nombre = nombre_canal(extinf)
        if not canal_permitido(nombre):
            descartados.append(grupo + " / " + nombre)
            continue

        if grupo.casefold() in GRUPOS_PRIORITARIOS:
            extinf = poner_prefijo(extinf, grupo)
            destino = prioritarios
        else:
            destino = normales

        contador[obtener_grupo(extinf)] += 1
        destino.append(extinf)
        destino.extend(resto)

    return prioritarios, normales, contador, descartados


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
        lineas = descargar_lineas(URL, "lista principal")
    except requests.RequestException as e:
        # Solo el tipo de error: el mensaje de requests contiene la URL
        sys.exit("Error descargando la lista principal: " + type(e).__name__)

    if not any(l.strip().startswith("#EXTINF") for l in lineas):
        sys.exit("La lista principal no parece una M3U (¿Dropbox devuelve HTML? prueba dl=1)")

    # Diagnostico: categorias que existen en la lista (solo nombres)
    grupos_dropbox = Counter(
        obtener_grupo(e) or "(sin grupo)" for e, _ in leer_bloques(lineas)
    )
    print("Categorias en la lista principal:")
    for g, n in sorted(grupos_dropbox.items()):
        print("  - " + g + ": " + str(n))

    prioritarios, normales, contador, descartados = procesar(lineas)

    # Para ajustar nombres: canales de las 4 categorias que NO han entrado (solo nombres)
    if descartados:
        print("Canales de las 4 categorias NO incluidos: " + str(len(descartados)))
        for d in descartados[:100]:
            print("  - " + d)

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
