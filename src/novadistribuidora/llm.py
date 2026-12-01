"""Extractor con LangChain + OpenRouter y salida estructurada (Pydantic)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from langchain_core.messages import HumanMessage, SystemMessage

from novadistribuidora.config import Ajustes
from novadistribuidora.datos import Catalogo
from novadistribuidora.extraccion import Extraccion
from novadistribuidora.prompts import construir_sistema, construir_usuario

log = logging.getLogger(__name__)


class ErrorLLM(RuntimeError):
    """El modelo no respondió o no devolvió una extracción válida."""


@dataclass
class Uso:
    """Consumo de una llamada (para trazas y comparación de costo)."""

    modelo: str
    tokens_entrada: int = 0
    tokens_salida: int = 0
    costo_usd: float = 0.0
    latencia_llm_ms: float = 0.0
    desde_cache: bool = False
    extra: dict = field(default_factory=dict)


class Extractor(Protocol):
    def extraer(self, mensajes: list[str]) -> tuple[Extraccion, Uso]: ...


class ExtractorLLM:
    """Una llamada al modelo por solicitud. Caché en memoria (y opcional en disco para la evaluación)."""

    def __init__(self, ajustes: Ajustes, catalogo: Catalogo, modelo: str | None = None,
                 variante: str | None = None, cache_dir: Path | None = None) -> None:
        from langchain_openai import ChatOpenAI  # import diferido: las pruebas no lo necesitan

        self.modelo = modelo or ajustes.llm_model
        self.variante = variante or ajustes.variante_prompt
        self.esfuerzo = ajustes.llm_reasoning_effort
        self._sistema = construir_sistema(catalogo, self.variante)
        extra_body: dict = {"usage": {"include": True}}
        if self.esfuerzo and self.esfuerzo not in ("default", "auto"):
            extra_body["reasoning"] = {"effort": self.esfuerzo, "exclude": True}
        llm = ChatOpenAI(
            model=self.modelo, api_key=ajustes.openrouter_api_key, base_url=ajustes.openrouter_base_url,
            temperature=ajustes.llm_temperature, timeout=ajustes.llm_timeout_s,
            max_retries=ajustes.llm_max_reintentos, extra_body=extra_body,
            default_headers={"X-Title": "NovaDistribuidora pedidos"},
        )
        self._cadena = llm.with_structured_output(Extraccion, method="json_schema", strict=True, include_raw=True)
        self._cache: OrderedDict[str, Extraccion] = OrderedDict()
        self._cache_max = ajustes.cache_max_entradas
        self._lock = threading.Lock()
        self._cache_dir = cache_dir
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def _clave(self, mensajes: list[str]) -> str:
        esquema = json.dumps(Extraccion.model_json_schema(), sort_keys=True)  # si cambia el esquema, no se reutiliza
        crudo = json.dumps([self.modelo, self.variante, self.esfuerzo, self._sistema, esquema, mensajes],
                           ensure_ascii=False)
        return hashlib.sha256(crudo.encode("utf-8")).hexdigest()

    def extraer(self, mensajes: list[str]) -> tuple[Extraccion, Uso]:
        clave = self._clave(mensajes)
        with self._lock:
            if clave in self._cache:
                self._cache.move_to_end(clave)
                return self._cache[clave], Uso(self.modelo, desde_cache=True)
        archivo = self._cache_dir / f"{clave}.json" if self._cache_dir else None
        if archivo and archivo.exists():
            guardado = json.loads(archivo.read_text(encoding="utf-8"))
            uso = Uso(**guardado["uso"])
            uso.desde_cache = True
            return Extraccion.model_validate(guardado["extraccion"]), uso

        inicio = time.perf_counter()
        try:
            resultado = self._cadena.invoke(
                [SystemMessage(self._sistema), HumanMessage(construir_usuario(mensajes))]
            )
        except Exception as exc:  # red, timeout, 4xx/5xx de OpenRouter
            raise ErrorLLM(f"Fallo al llamar al modelo {self.modelo}: {exc}") from exc
        latencia = (time.perf_counter() - inicio) * 1000
        extraccion = resultado.get("parsed")
        if extraccion is None:
            error = resultado.get("parsing_error")
            raise ErrorLLM(f"El modelo {self.modelo} no devolvió una extracción válida: {error}")
        uso = _uso_de(resultado.get("raw"), self.modelo, latencia)

        with self._lock:
            self._cache[clave] = extraccion
            while len(self._cache) > self._cache_max:
                self._cache.popitem(last=False)
        if archivo:
            temporal = archivo.with_suffix(f".{threading.get_ident()}.tmp")
            temporal.write_text(json.dumps({"extraccion": extraccion.model_dump(), "uso": uso.__dict__},
                                           ensure_ascii=False), encoding="utf-8")
            os.replace(temporal, archivo)
        return extraccion, uso


def _uso_de(raw, modelo: str, latencia_ms: float) -> Uso:
    uso = Uso(modelo=modelo, latencia_llm_ms=round(latencia_ms, 1))
    meta = getattr(raw, "response_metadata", {}) or {}
    tokens = meta.get("token_usage") or {}
    uso.tokens_entrada = int(tokens.get("prompt_tokens") or 0)
    uso.tokens_salida = int(tokens.get("completion_tokens") or 0)
    uso.costo_usd = float(tokens.get("cost") or 0.0)
    uso.extra = {"proveedor": meta.get("model_provider") or meta.get("provider"), "modelo_real": meta.get("model_name")}
    return uso
