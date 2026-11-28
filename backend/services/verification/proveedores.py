"""Proveedores del LLM con API tipo OpenAI y su modelo gratuito por defecto.

Se elige con `LLM_PROVIDER`; `LLM_MODEL` y `LLM_BASE_URL` sobrescriben el preset. `local` es un
servidor propio (llama-server): exige `LLM_BASE_URL` y su clave es opcional.
Ojo: `LLM_BASE_URL` y `LLM_MODEL` del entorno o de `backend/.env` ganan sobre el preset, aunque se cambie
`LLM_PROVIDER`; al usar un proveedor hay que dejarlos vacíos.
Las URL y los modelos se verificaron contra la documentación de cada proveedor el 2026-11-28; los
planes gratuitos cambian, así que conviene revisar el modelo si un proveedor empieza a rechazarlo.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    base_url: str | None
    model: str
    needs_key: bool = True
    # Parámetros extra del cuerpo de chat completions (p. ej. apagar el razonamiento de GLM).
    extra_body: dict | None = None


PRESETS: dict[str, Preset] = {
    "glm": Preset(
        "https://api.z.ai/api/paas/v4", "glm-4.7-flash", extra_body={"thinking": {"type": "disabled"}}
    ),
    "gemini": Preset("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.1-flash-lite"),
    "groq": Preset("https://api.groq.com/openai/v1", "openai/gpt-oss-120b"),
    "mistral": Preset("https://api.mistral.ai/v1", "mistral-small-latest"),
    "openrouter": Preset("https://openrouter.ai/api/v1", "openrouter/free"),
    "deepseek": Preset("https://api.deepseek.com", "deepseek-flash"),
    "local": Preset(None, "qwen", needs_key=False),
}
