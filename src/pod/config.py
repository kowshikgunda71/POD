from typing import Literal
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str
    openai_api_key: str = ""
    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    store_id: str

    etsy_client_id: str = ""
    etsy_client_secret: str = ""
    etsy_shop_id: str = ""

    printify_api_key: str = ""
    printify_shop_id: str = ""

    shopify_store_domain: str = ""
    shopify_access_token: str = ""
    store_marketplace: Literal["etsy", "printify", "shopify"] = "etsy"

    canva_client_id: str = ""
    canva_client_secret: str = ""
    canva_access_token: str = ""

    telegram_bot_token: str = ""
    telegram_chat_id: int = 0  # Daisy's chat ID — required for approval prompts

    aws_region: str = "us-east-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    sqs_queue_url: str = ""

    r2_bucket: str = "pod-assets"
    r2_endpoint_url: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""

    internal_api_token: str = "changeme"
    approval_api_url: str = "http://localhost:8000"
    workflow_runner_api_url: str = "http://localhost:8001"
    litellm_config_path: str = "config/litellm.yaml"
