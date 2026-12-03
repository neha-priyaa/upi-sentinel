"""SIMULATED NPCI dispute-switch webhook endpoint.

*** SIMULATION ONLY — this service is a local mock. It is NOT connected to
*** NPCI, any bank, or any payment system. It exists so the chargeback
*** notification flow can be demonstrated and tested end-to-end.

Run:  python -m webhook.api        (starts uvicorn on 127.0.0.1:8001)

Endpoints:
    POST /npci/chargeback   accept a chargeback notification, return an ack
    GET  /health            liveness probe for the mock switch
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from typing import Optional

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field

logger = logging.getLogger("upi_sentinel.npci_api")

app = FastAPI(
    title="UPI Sentinel — Mock NPCI Dispute Switch",
    description="SIMULATION ONLY. A local mock of an NPCI chargeback "
    "notification endpoint for prototype demonstration. Not connected to "
    "any real payment system.",
    version="0.1.0",
)


class ChargebackNotification(BaseModel):
    """Payload UPI Sentinel sends for eligible auto-refund / chargeback cases."""

    event_id: str = Field(..., description="Unique notification event id")
    event_type: str = Field("CHARGEBACK_NOTIFICATION")
    simulation_label: str = Field(..., description="Must identify this as a simulation")
    audit_id: str
    utr: Optional[str] = None
    account_id: str
    amount: float = Field(..., gt=0)
    currency: str = "INR"
    verdict: str
    risk_rating: str
    generated_at: str


@app.post("/npci/chargeback")
def receive_chargeback(notification: ChargebackNotification) -> dict:
    """Mock switch: validate and acknowledge the notification."""
    logger.info(
        "Mock NPCI switch received event %s for audit %s",
        notification.event_id,
        notification.audit_id,
    )
    return {
        "ack": True,
        "event_id": notification.event_id,
        "switch_ref": f"NPCI-SWITCH-{uuid.uuid4().hex[:10].upper()}",
        "received_at": datetime.now().isoformat(),
        "simulation": True,
        "note": "Mock endpoint — no funds movement, no real NPCI system involved.",
    }


@app.get("/health")
def health() -> dict:
    return {"status": "mock-npci-switch-up", "simulation": True}


if __name__ == "__main__":
    port = int(os.environ.get("NPCI_WEBHOOK_PORT", "8001"))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
