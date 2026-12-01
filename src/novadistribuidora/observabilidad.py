"""Trazas en MLflow sin acoplar la disponibilidad de la API a la de MLflow.

- Un hilo vigila `GET {MLFLOW_TRACKING_URI}/health`. Mientras MLflow responde, el tracing está activo; si
  deja de responder, se desactiva (las solicitudes no esperan a MLflow) y `/health` informa `degradado`.
- Cuando MLflow vuelve, se reconfigura solo (experimento + autolog de LangChain), sin reiniciar la API.
- La exportación de trazas es asíncrona; los reintentos HTTP de MLflow se acotan para fallar rápido.
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Iterator
from typing import Any

log = logging.getLogger(__name__)

# Antes de importar mlflow: exportación asíncrona y llamadas HTTP cortas.
os.environ.setdefault("MLFLOW_ENABLE_ASYNC_TRACE_LOGGING", "true")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_TIMEOUT", "5")
os.environ.setdefault("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
os.environ.setdefault("MLFLOW_ASYNC_TRACE_LOGGING_RETRY_TIMEOUT", "30")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
os.environ.setdefault("GIT_PYTHON_REFRESH", "quiet")


_SONDEOS = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="mlflow-sondeo")


class Observabilidad:
    def __init__(self, tracking_uri: str | None, experimento: str, intervalo_s: float = 10.0,
                 timeout_s: float = 2.0) -> None:
        self.tracking_uri = tracking_uri.rstrip("/") if tracking_uri else None
        self.experimento = experimento
        self.intervalo_s = intervalo_s
        self.timeout_s = timeout_s
        self.disponible = False
        self.motivo: str | None = None if tracking_uri else "MLFLOW_TRACKING_URI no está configurado"
        self._configurado = False
        self._ultima_revision = 0.0
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    # ------------------------------------------------------------------ ciclo de vida
    def iniciar(self) -> None:
        if not self.tracking_uri:
            self._desactivar_tracing()
            return
        self.revisar()
        self._hilo = threading.Thread(target=self._vigilar, name="mlflow-salud", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self.disponible:
            with contextlib.suppress(Exception):
                import mlflow

                mlflow.flush_trace_async_logging()

    def _vigilar(self) -> None:
        while not self._parar.wait(self.intervalo_s):
            self.revisar()

    # ------------------------------------------------------------------ salud
    def _responde(self, timeout_s: float | None = None) -> tuple[bool, str | None]:
        limite = timeout_s or self.timeout_s

        def sondear() -> tuple[bool, str | None]:
            with urllib.request.urlopen(f"{self.tracking_uri}/health", timeout=limite) as r:
                return (r.status == 200), (None if r.status == 200 else f"MLflow respondió HTTP {r.status}")

        # en un hilo con límite real: la resolución DNS de un contenedor detenido puede tardar varios segundos
        futuro = _SONDEOS.submit(sondear)
        try:
            return futuro.result(timeout=limite + 0.2)
        except concurrent.futures.TimeoutError:
            return False, f"MLflow no disponible en {self.tracking_uri}: sin respuesta en {limite:g} s"
        except Exception as exc:  # conexión rechazada, DNS, HTTP...
            return False, f"MLflow no disponible en {self.tracking_uri}: {type(exc).__name__}"

    def revisar_si_vieja(self, max_edad_s: float = 2.0) -> bool:
        """Para /health: si el último sondeo tiene más de `max_edad_s`, vuelve a sondear (sin ventana ciega)."""
        if not self.tracking_uri:
            return False
        if time.monotonic() - self._ultima_revision > max_edad_s:
            return self.revisar(timeout_s=min(self.timeout_s, 1.0))
        return self.disponible

    def revisar(self, timeout_s: float | None = None) -> bool:
        """Revisa MLflow y activa/desactiva el tracing según corresponda. Nunca lanza excepciones."""
        ok, motivo = self._responde(timeout_s)
        self._ultima_revision = time.monotonic()
        with self._lock:
            if ok and not self._configurado:
                try:
                    self._configurar()
                    self._configurado = True
                except Exception as exc:
                    ok, motivo = False, f"MLflow responde pero no se pudo configurar: {type(exc).__name__}: {exc}"
            if ok and not self.disponible:
                self._activar_tracing()
                log.info("MLflow disponible: tracing activo")
            elif not ok and self.disponible:
                self._desactivar_tracing()
                self._configurado = False  # al volver se recrea el experimento si MLflow perdió su estado
                log.warning("MLflow no disponible: tracing desactivado (%s)", motivo)
            elif not ok:
                self._desactivar_tracing()
            self.disponible, self.motivo = ok, motivo
        return ok

    def _configurar(self) -> None:
        import mlflow

        mlflow.set_tracking_uri(self.tracking_uri)
        mlflow.set_experiment(self.experimento)
        mlflow.langchain.autolog(silent=True)

    @staticmethod
    def _activar_tracing() -> None:
        with contextlib.suppress(Exception):
            import mlflow

            mlflow.tracing.enable()

    @staticmethod
    def _desactivar_tracing() -> None:
        with contextlib.suppress(Exception):
            import mlflow

            mlflow.tracing.disable()

    # ------------------------------------------------------------------ spans
    @contextlib.contextmanager
    def span(self, nombre: str, tipo: str = "CHAIN", entradas: Any = None) -> Iterator[Any]:
        """Span de MLflow si está disponible; si no, un objeto nulo. Un error de MLflow nunca rompe la solicitud."""
        if not self.disponible:
            yield _SpanNulo()
            return
        try:
            import mlflow

            cm = mlflow.start_span(name=nombre, span_type=tipo)
            span = cm.__enter__()
        except Exception:
            yield _SpanNulo()
            return
        try:
            if entradas is not None:
                with contextlib.suppress(Exception):
                    span.set_inputs(entradas)
            yield _SpanSeguro(span)
        except BaseException as exc:
            with contextlib.suppress(Exception):
                cm.__exit__(type(exc), exc, exc.__traceback__)
            raise
        else:
            with contextlib.suppress(Exception):
                cm.__exit__(None, None, None)

    def etiquetar_traza(self, tags: dict[str, str]) -> None:
        if not self.disponible:
            return
        with contextlib.suppress(Exception):
            import mlflow

            mlflow.update_current_trace(tags=tags)


class _SpanNulo:
    trace_id = None

    def set_outputs(self, *_: Any) -> None: ...
    def set_attributes(self, *_: Any) -> None: ...
    def set_attribute(self, *_: Any) -> None: ...


class _SpanSeguro:
    def __init__(self, span: Any) -> None:
        self._span = span
        self.trace_id = getattr(span, "trace_id", None)

    def set_outputs(self, valor: Any) -> None:
        with contextlib.suppress(Exception):
            self._span.set_outputs(valor)

    def set_attributes(self, valores: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            self._span.set_attributes(valores)

    def set_attribute(self, clave: str, valor: Any) -> None:
        with contextlib.suppress(Exception):
            self._span.set_attribute(clave, valor)
