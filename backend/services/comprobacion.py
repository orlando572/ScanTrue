"""Calcula el estado «Comprobada» de un análisis a partir de la verificación del LLM y la revisión.

Función pura (sin red ni base de datos): recibe las filas de `verificaciones_web` y `revisiones`
tal como las devuelve PostgREST. Reglas en docs/avisos/contrato_issue_20.md, sección 1.
"""

from backend.schemas.comprobacion import Comprobacion

# Conclusiones del verificador (nuevas y viejas); cualquier otro valor cuenta como comprobada pero no se muestra.
LLM_CONCLUSIONS = (
    "verdadera", "falsa", "enganosa", "no_comprobada",
    "respaldada", "contradicha", "fuera_de_contexto", "evidencia_insuficiente",
)
# Una revisión «descartado» no cuenta.
ADMIN_DECISIONS = ("aprobado", "corregido")

# Columnas que hacen falta de cada tabla.
VERIFICATION_FIELDS = "estado,conclusion,resumen,terminado_en"
REVIEW_FIELDS = "decision,etiqueta_final,fecha"


def _single(value):
    """PostgREST incrusta una relación 1:1 como objeto; por si acaso, admite lista."""
    if isinstance(value, list):
        return value[0] if value else None
    return value


def build_comprobacion(verification: dict | list | None, review: dict | list | None) -> Comprobacion:
    verification = _single(verification) or None
    review = _single(review) or None
    completed = bool(verification) and verification.get("estado") == "completada"
    conclusion = verification.get("conclusion") if completed else None
    llm = {
        "conclusion_llm": conclusion if conclusion in LLM_CONCLUSIONS else None,
        "resumen_llm": (verification.get("resumen") or None) if completed else None,
    }

    # 1. El administrador manda sobre el LLM.
    if review and review.get("decision") in ADMIN_DECISIONS:
        return Comprobacion(
            estado="comprobada_admin",
            fecha=review.get("fecha"),
            decision_admin=review["decision"],
            etiqueta_admin=review.get("etiqueta_final"),
            **llm,
        )
    # 2. El LLM terminó (también las copias de un texto igual, que conservan la fecha original).
    if completed:
        return Comprobacion(estado="comprobada_llm", fecha=verification.get("terminado_en"), **llm)
    # 3. No se pudo comprobar.
    if verification and verification.get("estado") == "fallida":
        return Comprobacion(estado="no_comprobada")
    # 4. Sin fila, pendiente o en proceso.
    return Comprobacion()
