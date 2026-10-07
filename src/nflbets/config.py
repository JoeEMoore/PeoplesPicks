from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    data_dir: Path = Field(default=Path("data"), alias="NFLBETS_DATA_DIR")
    db_path: Path = Field(default=Path("data/nflbets.db"), alias="NFLBETS_DB_PATH")

    polymarket_gamma_url: str = Field(
        default="https://gamma-api.polymarket.com",
        alias="POLYMARKET_GAMMA_URL",
    )
    polymarket_clob_url: str = Field(
        default="https://clob.polymarket.com",
        alias="POLYMARKET_CLOB_URL",
    )

    min_edge: float = Field(default=0.03, alias="MIN_EDGE")
    fee_buffer: float = Field(default=0.01, alias="FEE_BUFFER")
    min_liquidity_usd: float = Field(default=50.0, alias="MIN_LIQUIDITY_USD")
    max_position_usd: float = Field(default=25.0, alias="MAX_POSITION_USD")
    slippage: float = Field(default=0.01, alias="SLIPPAGE")
    time_stop_hours_before_kickoff: float = Field(
        default=0.5,
        alias="TIME_STOP_HOURS_BEFORE_KICKOFF",
    )

    twitter_bearer_token: str = Field(default="", alias="TWITTER_BEARER_TOKEN")
    twitter_enabled: bool = Field(default=False, alias="TWITTER_ENABLED")

    live_trading_enabled: bool = Field(default=False, alias="LIVE_TRADING_ENABLED")
    live_kill_switch: bool = Field(default=True, alias="LIVE_KILL_SWITCH")
    polymarket_private_key: str = Field(default="", alias="POLYMARKET_PRIVATE_KEY")
    polymarket_funder: str = Field(default="", alias="POLYMARKET_FUNDER")
    polymarket_chain_id: int = Field(default=137, alias="POLYMARKET_CHAIN_ID")

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "raw").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "processed").mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
