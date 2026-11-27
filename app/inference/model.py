"""Tray estimation models.

`PlaceholderModel` returns the same fixed estimate for any input so the pipeline can be built
and tested end to end. Replace it with a real model (local, open source: photos must not
leave the hospital) behind the same `predict` signature.
"""

from typing import Any, Protocol

Estimate = dict[str, Any]


class Model(Protocol):
    name: str

    def predict(self, request: dict[str, Any]) -> Estimate: ...


class PlaceholderModel:
    name = "placeholder-v0"

    _FIXED: Estimate = {
        "components": [
            {"name": "meat", "eaten_fraction": 0.5},
            {"name": "side", "eaten_fraction": 1.0},
            {"name": "vegetables", "eaten_fraction": 0.5},
            {"name": "soup", "eaten_fraction": 1.0},
        ],
        "confidence": 0.0,
    }

    def predict(self, request: dict[str, Any]) -> Estimate:
        return {"model": self.name, **self._FIXED}
