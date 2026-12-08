from pydantic import BaseModel, Field


class SignalMessage(BaseModel):
    kind: str = Field(pattern="^(offer|answer|ice)$")
    payload: dict

    @classmethod
    def validate_size(cls, payload: dict):
        import json
        if len(json.dumps(payload, separators=(",", ":"))) > 64_000:
            raise ValueError("Signal payload exceeds 64KB")
        return payload
