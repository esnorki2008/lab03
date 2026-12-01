"""Configuración: parámetros de negocio (config/params.yaml) + entorno (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

RAIZ = Path(os.getenv("NOVADISTRIBUIDORA_ROOT", Path(__file__).resolve().parents[2]))


def _cargar_env_local() -> None:
    """Carga .env de la raíz si existe (desarrollo local). En Docker las variables ya vienen del entorno."""
    archivo = RAIZ / ".env"
    if not archivo.exists():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        os.environ.setdefault(clave.strip(), valor)


@dataclass(frozen=True)
class Ajustes:
    openrouter_api_key: str
    openrouter_base_url: str
    llm_model: str
    llm_model_juez: str
    llm_temperature: float
    llm_timeout_s: float
    llm_max_reintentos: int
    llm_reasoning_effort: str
    mlflow_tracking_uri: str | None
    mlflow_experiment: str
    datos_dir: Path
    hora_corte: str
    variante_prompt: str
    cache_max_entradas: int
    max_mensajes: int
    max_caracteres_mensaje: int
    intervalo_salud_s: float
    timeout_salud_s: float

    @property
    def llm_configurado(self) -> bool:
        return bool(self.openrouter_api_key) and not self.openrouter_api_key.startswith("pegue-aqui")


@lru_cache(maxsize=1)
def obtener_ajustes() -> Ajustes:
    _cargar_env_local()
    params = yaml.safe_load((RAIZ / "config" / "params.yaml").read_text(encoding="utf-8"))
    datos_dir = Path(os.getenv("DATOS_DIR", "raw_data"))
    if not datos_dir.is_absolute():
        datos_dir = RAIZ / datos_dir
    return Ajustes(
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        openrouter_base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        llm_model=os.getenv("LLM_MODEL", "z-ai/glm-5.3-flash"),
        llm_model_juez=os.getenv("LLM_MODEL_JUEZ", "anthropic/claude-haiku-5.5"),
        llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0")),
        llm_timeout_s=float(os.getenv("LLM_TIMEOUT_S", "20")),
        llm_max_reintentos=int(os.getenv("LLM_MAX_REINTENTOS", "1")),
        llm_reasoning_effort=os.getenv("LLM_REASONING_EFFORT", "low").strip().lower(),
        mlflow_tracking_uri=os.getenv("MLFLOW_TRACKING_URI") or None,
        mlflow_experiment=os.getenv("MLFLOW_EXPERIMENT", "novadistribuidora-pedidos"),
        datos_dir=datos_dir,
        hora_corte=str(params["negocio"]["hora_corte"]),
        variante_prompt=os.getenv("PROMPT_VARIANTE", params["asistente"]["variante_prompt"]),
        cache_max_entradas=int(params["asistente"]["cache_max_entradas"]),
        max_mensajes=int(params["limites_solicitud"]["max_mensajes"]),
        max_caracteres_mensaje=int(params["limites_solicitud"]["max_caracteres_mensaje"]),
        intervalo_salud_s=float(params["mlflow"]["intervalo_salud_s"]),
        timeout_salud_s=float(params["mlflow"]["timeout_salud_s"]),
    )
