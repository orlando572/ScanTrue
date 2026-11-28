"""Búsqueda en Tavily: una consulta limpia, solo en los sitios de confianza.

A Tavily solo salen la consulta y los dominios: nunca el usuario, la cuenta ni la URL de la página.
"""

import logging
import re
import unicodedata
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, replace
from urllib.parse import urlparse

import httpx

from backend.core.config import FactCheckSettings, SearchSettings
from backend.services.verification.sitios import (
    SITIOS, dominio_base, es_listado, es_verificador_de_factcheck, host_de, seccion_excluida, tipo_de,
)

logger = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"
MAX_RESULTADOS = 10
TAVILY_PEDIDOS = 20  # se piden más para poder filtrar y aun así quedarse con 10
MAX_POR_SITIO = 2
FACTCHECK_URL = "https://factchecktools.googleapis.com/v1alpha1/claims:search"
EXTRACTO_MAX = 400
CONSULTA_MAX = 250

URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
MESES = r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)"
FECHA = re.compile(rf"\b\d{{1,2}}\s+de\s+{MESES}(?:\s+(?:de|del)\s+\d{{4}})?|\b\d{{1,2}}[/-]\d{{1,2}}[/-]\d{{2,4}}\b", re.I)
# Líneas enteras que no son la noticia.
LINEA_RUIDO = re.compile(
    r"^\s*(?:compartir|comparte|lee\s+tambi[eé]n|te\s+puede\s+interesar|s[ií]guenos|suscr[ií]bete|"
    r"publicidad|etiquetas?|por\s+(?:la\s+)?redacci[oó]n|redacci[oó]n\b|por\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ.]*(?:\s+[A-ZÁÉÍÓÚÑ][\wáéíóúñ.]*){0,3}\s*$)",
    re.I,
)
# Frases gancho completas (se saltan) y palabras gancho al inicio de una frase (se quitan).
GANCHO_FRASE = re.compile(
    r"antes\s+de\s+que\s+(?:lo|la|lo\s+vayan\s+a)\s+(?:borren|eliminen|censuren)|^\W*(?:comparte|difunde|reenv[ií]a)\b|"
    r"no\s+lo\s+vas\s+a\s+creer",
    re.I,
)
GANCHO_INICIO = re.compile(
    r"^\W*(?:atenci[oó]n|urgente|alerta|importante|ojo|cuidado|[uú]ltima\s+hora|viral|incre[ií]ble)\b\W*",
    re.I,
)


def _recortar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[:limite].rsplit(" ", 1)[0]
    return (corte or texto[:limite]).rstrip(" ,;:")


def _frases(texto: str) -> list[str]:
    """Frases de la noticia ya limpias: sin ruido, URL, fechas, emojis ni ganchos."""
    lineas = [l for l in (texto or "").splitlines() if not (len(l.strip()) < 80 and LINEA_RUIDO.match(l))]
    limpio = EMOJI.sub(" ", FECHA.sub(" ", URL.sub(" ", " ".join(lineas))))
    limpio = re.sub(r"\s+", " ", limpio).strip()
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", limpio) if f.strip()]
    frases = [GANCHO_INICIO.sub("", f).strip() for f in frases if not GANCHO_FRASE.search(f)]
    return [f for f in frases if len(f) > 1]


def armar_consulta(texto: str) -> str:
    """Las primeras frases de la noticia, sin ruido, hasta unos 250 caracteres (sin LLM)."""
    consulta = ""
    for frase in _frases(texto):
        if consulta and len(consulta) + 1 + len(frase) > CONSULTA_MAX:
            break
        consulta = f"{consulta} {frase}".strip()
    return _recortar(consulta, CONSULTA_MAX)


PALABRAS_VACIAS = frozenset(
    "a al algo algun alguna algunas alguno algunos ante antes aqui asi aun aunque bajo cada casi como con contra cual "
    "cuales cuando de del desde donde dos durante e el ella ellas ello ellos en entre era eran es esa esas ese eso esos "
    "esta estaba estan estar este esto estos fue fueron ha habia han hasta hay la las le les lo los mas me mi mientras "
    "muy ni no nos nuestro o otra otras otro otros para pero poco por porque que quien quienes se segun ser si sido "
    "sin sobre solo su sus tambien tanto te tiene tienen todo todos tras tu un una unas uno unos y ya ayer hoy compartir comparte lee tambien "
    "mañana informo informa informaron anuncio anuncia dijo dice indico segun senalo afirmo".split()
)
CONSULTA_CORTA_PALABRAS = 8


def armar_consulta_corta(texto: str) -> str:
    """Entre 6 y 8 palabras clave del comienzo de la noticia (sin LLM), para buscadores que exigen consultas cortas."""
    inicio = " ".join(_frases(texto))[:300]
    palabras, vistas = [], set()
    for palabra in re.findall(r"[\wÁÉÍÓÚÜÑáéíóúüñ%]+", inicio):
        clave = "".join(c for c in unicodedata.normalize("NFD", palabra.lower()) if not unicodedata.combining(c))
        if clave in PALABRAS_VACIAS or clave in vistas or (len(clave) < 3 and not clave.isdigit()):
            continue
        vistas.add(clave)
        palabras.append(palabra)
        if len(palabras) == CONSULTA_CORTA_PALABRAS:
            break
    return " ".join(palabras)


def normalizar_fecha(valor) -> str | None:
    """`AAAA-MM-DD` desde RFC 2822 («Fri, 09 Jun 2023 00:27:41 GMT») o ISO 8601; None si no se entiende."""
    texto = str(valor or "").strip()
    if not texto:
        return None
    try:
        fecha = parsedate_to_datetime(texto)
        if fecha.tzinfo is not None:
            fecha = fecha.astimezone(timezone.utc)
        return fecha.date().isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return None


def _titulo_clave(titulo: str) -> str:
    """Título para comparar duplicados: sin sufijos tras « | » (sección y medio), en minúsculas."""
    principal = titulo.split(" | ")[0].strip()
    return re.sub(r"\s+", " ", (principal if len(principal) >= 10 else titulo).lower())


class BusquedaError(RuntimeError):
    code = "busqueda_no_disponible"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


@dataclass(frozen=True)
class Resultado:
    n: int
    titulo: str
    url: str
    dominio: str
    fecha: str | None
    extracto: str
    tipo: str = "medio"
    origen: str = "busqueda"


_dominio = host_de


class FactCheck:
    """Google Fact Check Tools: verificaciones ya publicadas. Opcional; si falla, no estorba."""

    def __init__(self, settings: FactCheckSettings, *, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            timeout=settings.timeout, transport=transport, trust_env=False,
            headers={"X-Goog-Api-Key": settings.api_key},
        )

    def buscar(self, consulta: str) -> list[Resultado]:
        if not consulta:
            return []
        try:
            response = self._client.get(FACTCHECK_URL, params={
                "query": consulta, "languageCode": "es", "pageSize": 10,
            })
            if not response.is_success:
                logger.warning("Google Fact Check respondió HTTP %s; se sigue sin él", response.status_code)
                return []
            claims = response.json().get("claims") or []
        except (httpx.HTTPError, ValueError, AttributeError):
            logger.warning("Google Fact Check no respondió; se sigue sin él")
            return []
        resultados: list[Resultado] = []
        for claim in claims if isinstance(claims, list) else []:
            if not isinstance(claim, dict):
                continue
            afirmacion = re.sub(r"\s+", " ", str(claim.get("text") or "")).strip()
            for review in claim.get("claimReview") or []:
                if not isinstance(review, dict):
                    continue
                url = str(review.get("url") or "").strip()
                if not url.startswith(("http://", "https://")) or not es_verificador_de_factcheck(url) or seccion_excluida(url) or es_listado(url):
                    continue
                calificacion = re.sub(r"\s+", " ", str(review.get("textualRating") or "")).strip()
                extracto = f"Afirmación: {_recortar(afirmacion, 200)} · Calificación del verificador: {calificacion or 'sin calificación'}"
                resultados.append(Resultado(
                    n=0, titulo=_recortar(re.sub(r"\s+", " ", str(review.get("title") or afirmacion)).strip(), 200) or _dominio(url),
                    url=url, dominio=_dominio(url), fecha=normalizar_fecha(review.get("reviewDate")),
                    extracto=_recortar(extracto, EXTRACTO_MAX), tipo="verificador", origen="factcheck",
                ))
        return resultados


class Buscador:
    def __init__(
        self, settings: SearchSettings, *, transport: httpx.BaseTransport | None = None,
        factcheck: FactCheck | None = None,
    ) -> None:
        self.factcheck = factcheck
        self._client = httpx.Client(
            timeout=settings.timeout, transport=transport, trust_env=False,
            headers={"Authorization": f"Bearer {settings.api_key}"},
        )

    def buscar(self, consulta: str) -> list[Resultado]:
        """Fact Check (si hay) y Tavily, sin repetidos por URL ni por (dominio, título), numerados 1..k."""
        previos = self.factcheck.buscar(armar_consulta_corta(consulta)) if self.factcheck else []
        unidos, urls, titulos = [], set(), set()
        for r in [*previos, *self._tavily(consulta)]:
            clave = (r.dominio, _titulo_clave(r.titulo))
            if r.url in urls or clave in titulos:
                continue
            urls.add(r.url)
            titulos.add(clave)
            unidos.append(r)
        return [replace(r, n=i) for i, r in enumerate(unidos, start=1)]

    def _tavily(self, consulta: str) -> list[Resultado]:
        body = {
            "query": consulta, "search_depth": "basic", "max_results": TAVILY_PEDIDOS,
            "include_domains": SITIOS, "include_published_date": True,
        }
        try:
            response = self._client.post(TAVILY_URL, json=body)
        except httpx.TimeoutException:
            raise BusquedaError("Tavily no respondió a tiempo.", "tiempo_agotado") from None
        except httpx.TransportError as exc:
            raise BusquedaError(f"No se pudo conectar con Tavily ({type(exc).__name__}).") from None
        if response.status_code in (401, 403):
            raise BusquedaError("Tavily rechazó la clave de API.", "no_autorizado")
        if not response.is_success:
            raise BusquedaError(f"Tavily respondió HTTP {response.status_code}.")
        try:
            filas = response.json().get("results") or []
        except (ValueError, AttributeError):
            raise BusquedaError("La respuesta de Tavily no es JSON.") from None
        resultados, vistas, titulos, por_sitio = [], set(), set(), {}
        for fila in filas:
            if not isinstance(fila, dict):
                continue
            url = str(fila.get("url") or "").strip()
            tipo = tipo_de(url)
            if not url.startswith(("http://", "https://")) or url in vistas or tipo is None or seccion_excluida(url) or es_listado(url):
                continue
            if por_sitio.get(dominio_base(url), 0) >= MAX_POR_SITIO:
                continue
            vistas.add(url)
            titulo = _recortar(re.sub(r"\s+", " ", str(fila.get("title") or "")).strip(), 200) or _dominio(url)
            clave = (_dominio(url), _titulo_clave(titulo))
            if clave in titulos:  # mismo medio y mismo título con otra URL
                continue
            titulos.add(clave)
            por_sitio[dominio_base(url)] = por_sitio.get(dominio_base(url), 0) + 1
            resultados.append(Resultado(
                n=len(resultados) + 1,
                titulo=titulo,
                url=url,
                dominio=_dominio(url),
                fecha=normalizar_fecha(fila.get("published_date")),
                tipo=tipo,
                extracto=_recortar(re.sub(r"\s+", " ", str(fila.get("content") or "")).strip(), EXTRACTO_MAX),
            ))
        return resultados[:MAX_RESULTADOS]
