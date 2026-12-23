import os
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr


def settings():
    values = {}
    for filename in (".env", "env"):
        path = Path(__file__).resolve().parents[1] / filename
        if path.is_file():
            for line in path.read_text().splitlines():
                key, sep, value = line.strip().removeprefix("export ").partition("=")
                if sep and key.strip().startswith(("LLM_", "DRAFT_")):
                    values[key.strip()] = value.strip().strip("\"'")
    return {**values, **os.environ}


class Config(BaseModel):
    url: str = Field("", repr=False)
    model: str = ""
    key: SecretStr = SecretStr("")
    candidates: int = Field(10, ge=3, le=127)
    proposals: int = Field(3, ge=1, le=3)
    revisions: int = Field(1, ge=0, le=1)
    finalists: int = Field(3, ge=1, le=3)
    calls: int = Field(4, ge=1, le=12)
    seconds: float = Field(45, gt=0, le=600)
    parallel: int = Field(4, ge=1, le=16)

    @property
    def enabled(self):
        return bool(self.model and self.url)

    @classmethod
    def load(cls):
        env = settings()
        params = {
            k[6:].lower(): v
            for k, v in env.items()
            if k.startswith("DRAFT_")
            and k[6:].lower() in cls.model_fields.keys() - {"url", "model", "key"}
        }
        return cls(
            url=env.get("LLM_BASE_URL", ""),
            model=env.get("LLM_MODEL", ""),
            key=env.get("LLM_API_KEY", ""),
            **params,
        )
