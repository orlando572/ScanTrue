"""Configuración local; las credenciales se leen sin guardarlas en Git."""

from dataclasses import dataclass
from datetime import datetime
import json
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from backend.services.verification.proveedores import PRESETS


logger = logging.getLogger(__name__)
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class AnalysisSettings:
    """Los pesos y temperaturas salen de datasets/combinacion_produccion/combinacion.json."""

    combination_file: Path

    @classmethod
    def from_environment(cls) -> "AnalysisSettings":
        load_dotenv(ENV_FILE, override=False)
        if os.getenv("ANALYSIS_MBERT_WEIGHT"):
            logger.warning(
                "ANALYSIS_MBERT_WEIGHT ya no se usa: los pesos vienen de la calibración conjunta."
            )
        from backend.models.contrato import COMBINATION_FILE

        return cls(combination_file=COMBINATION_FILE)


@dataclass(frozen=True)
class SupabaseSettings:
    url: str
    publishable_key: str
    secret_key: str | None

    @classmethod
    def from_environment(cls) -> "SupabaseSettings | None":
        load_dotenv(ENV_FILE, override=False)
        url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
        publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
        if not url or not publishable_key:
            return None
        secret_key = os.getenv("SUPABASE_SECRET_KEY", "").strip() or None
        return cls(url, publishable_key, secret_key)


@dataclass(frozen=True)
class BlockchainSettings:
    rpc_url: str
    chain_id: int
    private_key: str
    contract_address: str
    contract_abi: list[dict]
    deployment_block: int
    deployment_block_hash: str

    @classmethod
    def from_environment(cls) -> "BlockchainSettings | None":
        load_dotenv(ENV_FILE, override=False)
        private_key = os.getenv("BLOCKCHAIN_PRIVATE_KEY", "").strip()
        deployment = ENV_FILE.parent / ".local/contract.json"
        if not private_key or not deployment.is_file():
            return None
        data = json.loads(deployment.read_text(encoding="utf-8"))
        chain_id = int(os.getenv("BLOCKCHAIN_CHAIN_ID", "31337"))
        if int(data["chain_id"]) != chain_id:
            raise ValueError("El despliegue local pertenece a otra cadena.")
        return cls(
            rpc_url=os.getenv("BLOCKCHAIN_RPC_URL", "http://127.0.0.1:8545").strip(),
            chain_id=chain_id,
            private_key=private_key,
            contract_address=data["address"],
            contract_abi=data["abi"],
            deployment_block=int(data["deployment_block"]),
            deployment_block_hash=data["deployment_block_hash"],
        )


@dataclass(frozen=True)
class LlmSettings:
    """LLM de la verificación (API tipo OpenAI). Se elige con LLM_PROVIDER (ver proveedores.py).

    Sin LLM_PROVIDER pero con LLM_BASE_URL (configuración anterior) se comporta como `local`.
    Sin proveedor, o sin LLM_API_KEY cuando el proveedor la necesita, no hay LLM.
    """

    base_url: str
    model: str
    api_key: str | None
    timeout: float
    provider: str = "local"
    extra_body: dict | None = None
    # Los fija el panel (config_llm_parametros); el .env no los cambia.
    temperature: float = 0.0
    max_tokens: int = 800

    @classmethod
    def from_environment(cls) -> "LlmSettings | None":
        load_dotenv(ENV_FILE, override=False)
        provider = os.getenv("LLM_PROVIDER", "").strip().lower()
        base_override = os.getenv("LLM_BASE_URL", "").strip().rstrip("/")
        if not provider:
            if not base_override:
                return None
            provider = "local"
        preset = PRESETS.get(provider)
        if preset is None:
            raise ValueError(f"LLM_PROVIDER debe ser uno de: {', '.join(PRESETS)}.")
        api_key = os.getenv("LLM_API_KEY", "").strip() or None
        if preset.needs_key and not api_key:
            return None
        base_url = base_override or preset.base_url
        if not base_url:
            raise ValueError("LLM_PROVIDER=local exige LLM_BASE_URL.")
        raw_timeout = os.getenv("LLM_TIMEOUT", "").strip() or "120"
        try:
            timeout = float(raw_timeout)
        except ValueError:
            raise ValueError("LLM_TIMEOUT debe ser un número de segundos.") from None
        if not 0 < timeout <= 3600:
            raise ValueError("LLM_TIMEOUT debe estar entre 0 y 3600 segundos.")
        return cls(
            base_url=base_url.rstrip("/"),
            model=os.getenv("LLM_MODEL", "").strip() or preset.model,
            api_key=api_key,
            timeout=timeout,
            provider=provider,
            extra_body=preset.extra_body,
        )


def llm_config_secret() -> str | None:
    """Llave Fernet (LLM_CONFIG_SECRET) que cifra las claves de los proveedores del panel."""
    load_dotenv(ENV_FILE, override=False)
    return os.getenv("LLM_CONFIG_SECRET", "").strip() or None


@dataclass(frozen=True)
class VerificationSettings:
    """Cola de verificación web (incremento 2). Apagada salvo VERIFICATION_ENABLED=true."""

    enabled: bool
    max_attempts: int
    # Fecha de corte (D9): el barrido solo encola análisis posteriores. Sin ella no hay barrido.
    since: datetime | None
    # Tiempo previsto de un caso (búsqueda + LLM); solo sirve para dimensionar la reserva de la cola.
    case_seconds: float = 180.0

    @classmethod
    def from_environment(cls) -> "VerificationSettings":
        load_dotenv(ENV_FILE, override=False)
        enabled = os.getenv("VERIFICATION_ENABLED", "").strip().lower() in {"1", "true", "yes", "si", "sí"}
        raw_attempts = os.getenv("VERIFICATION_MAX_ATTEMPTS", "").strip() or "3"
        try:
            max_attempts = int(raw_attempts)
        except ValueError:
            raise ValueError("VERIFICATION_MAX_ATTEMPTS debe ser un número entero.") from None
        if not 1 <= max_attempts <= 10:
            raise ValueError("VERIFICATION_MAX_ATTEMPTS debe estar entre 1 y 10.")
        raw_since = os.getenv("VERIFICATION_DESDE", "").strip()
        since = None
        if raw_since:
            try:
                since = datetime.fromisoformat(raw_since)
            except ValueError:
                raise ValueError(
                    "VERIFICATION_DESDE debe ser una fecha ISO 8601, por ejemplo 2026-11-15T09:00:00-05:00."
                ) from None
            if since.tzinfo is None:
                raise ValueError("VERIFICATION_DESDE debe incluir la zona horaria.")
        return cls(enabled=enabled, max_attempts=max_attempts, since=since)


@dataclass(frozen=True)
class SearchSettings:
    """Búsqueda web con Tavily. Sin SEARCH_API_KEY no hay búsqueda."""

    api_key: str
    timeout: float
    provider: str = "tavily"

    @classmethod
    def from_environment(cls) -> "SearchSettings | None":
        load_dotenv(ENV_FILE, override=False)
        provider = os.getenv("SEARCH_PROVIDER", "").strip().lower()
        if provider and provider != "tavily":
            raise ValueError("SEARCH_PROVIDER solo admite tavily.")
        api_key = os.getenv("SEARCH_API_KEY", "").strip()
        if not api_key:
            return None
        raw_timeout = os.getenv("SEARCH_TIMEOUT", "").strip() or "15"
        try:
            timeout = float(raw_timeout)
        except ValueError:
            raise ValueError("SEARCH_TIMEOUT debe ser un número de segundos.") from None
        if not 0 < timeout <= 120:
            raise ValueError("SEARCH_TIMEOUT debe estar entre 0 y 120 segundos.")
        return cls(api_key=api_key, timeout=timeout)


@dataclass(frozen=True)
class FactCheckSettings:
    """Google Fact Check Tools (opcional). Sin FACTCHECK_API_KEY se omite, sin error."""

    api_key: str
    timeout: float = 8.0

    @classmethod
    def from_environment(cls) -> "FactCheckSettings | None":
        load_dotenv(ENV_FILE, override=False)
        api_key = os.getenv("FACTCHECK_API_KEY", "").strip()
        if not api_key:
            return None
        raw = os.getenv("FACTCHECK_TIMEOUT", "").strip() or "8"
        try:
            timeout = float(raw)
        except ValueError:
            raise ValueError("FACTCHECK_TIMEOUT debe ser un número de segundos.") from None
        if not 0 < timeout <= 60:
            raise ValueError("FACTCHECK_TIMEOUT debe estar entre 0 y 60 segundos.")
        return cls(api_key=api_key, timeout=timeout)


@dataclass(frozen=True)
class PushSettings:
    """Web Push con VAPID (issue #20). Sin las tres variables no hay push: los avisos se crean igual."""

    public_key: str
    private_key: str
    subject: str

    @classmethod
    def from_environment(cls) -> "PushSettings | None":
        load_dotenv(ENV_FILE, override=False)
        public_key = os.getenv("VAPID_PUBLIC_KEY", "").strip()
        private_key = os.getenv("VAPID_PRIVATE_KEY", "").strip()
        subject = os.getenv("VAPID_SUBJECT", "").strip()
        if not (public_key and private_key and subject):
            if public_key or private_key or subject:
                logger.warning(
                    "VAPID_PUBLIC_KEY, VAPID_PRIVATE_KEY y VAPID_SUBJECT van juntas: sin push hasta completarlas"
                )
            return None
        if not subject.startswith(("mailto:", "https://")):
            logger.warning("VAPID_SUBJECT debe empezar por mailto: o https://; sin push")
            return None
        return cls(public_key=public_key, private_key=private_key, subject=subject)


def web_origins() -> list[str]:
    """Orígenes de la web (web/) que pueden llamar a la API desde el navegador."""
    load_dotenv(ENV_FILE, override=False)
    value = os.getenv("WEB_ORIGINS", "http://127.0.0.1:5174,http://localhost:5174")
    return [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
