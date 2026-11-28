"""Sitios en los que se busca y su tipo (lista simple; la issue #18 la moverá a la administración).

Tipos: verificador (medios de verificación), agencia, oficial (Estado) y medio.
"""

from urllib.parse import parse_qs, urlparse

TIPOS = {
    "ojo-publico.com": "verificador", "maldita.es": "verificador",
    "chequeado.com": "verificador", "newtral.es": "verificador",
    "efe.com": "agencia", "afp.com": "agencia",
    "gob.pe": "oficial", "elperuano.pe": "oficial", "andina.pe": "oficial",
    "bbc.com": "medio", "elcomercio.pe": "medio", "gestion.pe": "medio", "rpp.pe": "medio",
    "larepublica.pe": "medio",  # es «verificador» solo bajo /verificador/
}
SITIOS = list(TIPOS)
# Agencias que publican sus verificaciones en subdominios (factual.afp.com, verifica.efe.com).
VERIFICADORES_DE_AGENCIA = ("afp.com", "efe.com")
SECCIONES_EXCLUIDAS = (
    "/opinion", "/publirreportaje", "/entretenimiento", "/espectaculos", "/farandula", "/columnistas", "/blogs",
)


def host_de(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _base(host: str, dominios) -> str | None:
    return next((d for d in dominios if host == d or host.endswith("." + d)), None)


def tipo_de(url: str) -> str | None:
    """El tipo del sitio de la URL, o None si no está en la lista."""
    base = _base(host_de(url), TIPOS)
    if base is None:
        return None
    if base == "larepublica.pe":
        return "verificador" if (urlparse(url).path or "").lower().startswith("/verificador/") else "medio"
    return TIPOS[base]


def es_verificador_de_factcheck(url: str) -> bool:
    """¿Se acepta una verificación de Google Fact Check publicada en esta URL?"""
    return tipo_de(url) == "verificador" or _base(host_de(url), VERIFICADORES_DE_AGENCIA) is not None


def seccion_excluida(url: str) -> bool:
    ruta = (urlparse(url).path or "").lower()
    return any(patron in ruta for patron in SECCIONES_EXCLUIDAS)

# Listados, archivos y buscadores internos: no son una nota concreta.
RUTAS_DE_LISTADO = (
    "/archivo", "/tag/", "/tags/", "/etiqueta", "/autor/", "/author/", "/buscar", "/busqueda", "/search", "/seccion",
)
SEGMENTOS_DE_TEMA = ("noticias", "tag", "tags", "tema", "temas", "etiqueta")
CLAVES_DE_BUSQUEDA = ("q", "s", "query")


def es_listado(url: str) -> bool:
    """¿La URL es un listado, archivo o búsqueda en vez de una nota?"""
    partes = urlparse(url)
    ruta = (partes.path or "").lower().rstrip("/") + "/"
    if any(patron in ruta for patron in RUTAS_DE_LISTADO) or ruta.endswith("/noticias/"):
        return True
    segmentos = ruta.strip("/").split("/")
    # Listado por tema: /noticias/fap, /tag/lluvias… (último segmento sin dígitos tras un segmento de listado).
    if len(segmentos) >= 2 and segmentos[-2] in SEGMENTOS_DE_TEMA and not any(c.isdigit() for c in segmentos[-1]):
        return True
    claves = {c.lower() for c in parse_qs(partes.query)}
    return any(c in CLAVES_DE_BUSQUEDA or c.startswith("contenido") for c in claves)


def dominio_base(url: str) -> str:
    """El dominio de la lista al que pertenece la URL (elcomercio.pe), o su host si no está."""
    host = host_de(url)
    return _base(host, TIPOS) or host
