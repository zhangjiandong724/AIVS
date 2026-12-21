from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


WORKSPACE_ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    """AIVS 2.0 后端运行时配置（支持环境变量覆盖）。"""

    model_config = SettingsConfigDict(
        env_prefix="AIVS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AIVS 2.0 Studio Engine"
    app_version: str = "2.0.0-alpha.15"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000

    # 持久化异步任务队列与 RTX 4080 显存单并发仲裁配置
    job_cpu_concurrency: int = 4
    job_gpu_concurrency: int = 1
    job_default_max_retries: int = 2
    job_retry_backoff_sec: float = 0.25
    sse_keepalive_sec: float = 15.0

    storage_dir: Path = Field(default_factory=lambda: WORKSPACE_ROOT / "storage")
    database_url: str | None = None

    # 媒体二进制工具覆盖路径（未指定时自动探测 PATH 与 WinGet 目录）
    ffmpeg_bin: str | None = None
    ffprobe_bin: str | None = None

    # 流式大文件摄取与 HTTP Range 参数
    max_upload_size_bytes: int = 10 * 1024 * 1024 * 1024  # 10 GiB 流式上限（告别 V1 15MB 限制）
    upload_chunk_bytes: int = 1024 * 1024                 # 1 MiB 写盘分片
    stream_chunk_bytes: int = 256 * 1024                  # 256 KiB HTTP Range 传输分片

    # 商业红线默认参数（严格遵循 AIVS 2.0 定稿方案）
    default_budget_cap_cny: float = 150.0
    default_order_budget_ratio: float = 0.25  # 算力硬红线默认 = 商业报价的 25%
    budget_warning_ratio: float = 0.80        # 达预算 80% 触发黄牌预警
    default_max_free_revisions: int = 2       # 商业合同默认含 2 轮免费改稿

    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:3000",
            "http://localhost:3000",
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ]
    )

    # 模型路由与 Provider 默认配置（支持运行时热切换，密钥绝不入 Git）
    default_provider_mode: str = "mock_offline"
    provider_http_timeout_sec: float = 90.0
    llm_max_schema_retries: int = 2
    comfyui_base_url: str = "http://127.0.0.1:8188"

    @property
    def resolved_storage_dir(self) -> Path:
        return self.storage_dir.resolve()

    @property
    def provider_config_path(self) -> Path:
        return self.resolved_storage_dir / "provider_config.json"

    @property
    def skills_config_path(self) -> Path:
        return self.resolved_storage_dir / "skills.json"

    @property
    def cas_dir(self) -> Path:
        return self.resolved_storage_dir / "cas"

    @property
    def thumbs_dir(self) -> Path:
        return self.resolved_storage_dir / "renders" / "thumbs"

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        db_path = self.resolved_storage_dir / "aivs.db"
        return f"sqlite:///{db_path.as_posix()}"

    def ensure_storage_layout(self) -> None:
        """确保存储目录结构完整（CAS / mounts / renders/thumbs / comfyui-templates）。"""
        base = self.resolved_storage_dir
        for sub in ("", "cas", "mounts", "renders", "renders/thumbs", "comfyui-templates"):
            (base / sub).mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
