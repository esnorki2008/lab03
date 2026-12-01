"""Punto de entrada de uvicorn: `uvicorn novadistribuidora.api.main:app`."""

import logging

from novadistribuidora.api.app import create_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("mlflow").setLevel(logging.ERROR)

app = create_app()
