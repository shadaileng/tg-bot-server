#!/usr/bin/env python3
"""一键部署 tg-bot-server 到 HuggingFace Docker Space。

使用方式：
    python scripts/deploy.py

前置条件：
    1. pip install huggingface_hub  (必需)
    2. pip install python-dotenv    (推荐，非必需)
    3. 项目根目录存在 .env 文件，包含 HF_TOKEN 等配置
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# 1. 加载 .env 文件
# ---------------------------------------------------------------------------

def load_dotenv(dotenv_path: Path) -> None:
    """从 .env 文件加载环境变量（不覆盖已存在的环境变量）。

    优先使用 python-dotenv，未安装时使用手动解析回退方案。
    """
    try:
        from dotenv import load_dotenv as _load
        _load(dotenv_path=dotenv_path, override=False)
        print(f"[OK] 已通过 python-dotenv 加载: {dotenv_path}")
    except ImportError:
        print("[WARN] python-dotenv 未安装，使用手动解析（pip install python-dotenv 可避免此提示）")
        if not dotenv_path.exists():
            raise FileNotFoundError(f"未找到 .env 文件: {dotenv_path}")

        with open(dotenv_path, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip()
                if key not in os.environ:
                    os.environ[key] = value
        print(f"[OK] 已手动加载: {dotenv_path}")


# ---------------------------------------------------------------------------
# 2. 校验必需环境变量
# ---------------------------------------------------------------------------

REQUIRED_VARS = [
    "HF_TOKEN",
    "HF_SPACE_ID",
    "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH",
    "TELEGRAM_BOT_TOKEN",
]


def validate_env() -> None:
    """校验所有必需环境变量，缺一则退出。"""
    missing = [k for k in REQUIRED_VARS if not os.getenv(k)]
    if missing:
        print(f"[ERROR] 缺少必需环境变量: {', '.join(missing)}")
        print("请检查项目根目录的 .env 文件是否配置完整。")
        sys.exit(1)
    print("[OK] 所有必需环境变量已就绪")


# ---------------------------------------------------------------------------
# 3. 部署核心逻辑
# ---------------------------------------------------------------------------

# 需要写入 Space Secrets 的变量
SECRET_KEYS = [
    "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH",
    "TELEGRAM_BOT_TOKEN",
]


def deploy() -> None:
    from huggingface_hub import (
        create_repo,
        upload_folder,
        add_space_secret,
        restart_space,
        HfApi,
    )

    token = os.environ["HF_TOKEN"]
    space_id = os.environ["HF_SPACE_ID"]
    api = HfApi(token=token)

    project_root = Path(__file__).resolve().parent.parent

    # ---- 3.1 创建 / 确认 Space ----
    print(f"\n>>> 步骤 1/4: 创建 Space {space_id} ...")
    create_repo(
        repo_id=space_id,
        repo_type="space",
        space_sdk="docker",
        token=token,
        exist_ok=True,
    )
    print("[OK] Space 已就绪")

    # ---- 3.2 上传文件 ----
    print(f"\n>>> 步骤 2/4: 上传项目文件到 {space_id} ...")

    # 读取 .dockerignore 规则，确保上传内容与 Docker build context 一致
    dockerignore = project_root / ".dockerignore"
    ignore_patterns = []
    if dockerignore.exists():
        with open(dockerignore, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#"):
                    ignore_patterns.append(line)

    # 部署脚本本身不需要上传到 Space
    ignore_patterns.append("scripts/")

    print(f"  过滤规则 ({len(ignore_patterns)} 条): {ignore_patterns[:6]}...")

    upload_folder(
        repo_id=space_id,
        repo_type="space",
        folder_path=str(project_root),
        token=token,
        ignore_patterns=ignore_patterns,
    )
    print("[OK] 文件上传完成（已过滤 .venv、.env 等无关文件）")

    # ---- 3.3 写入 Secrets ----
    print(f"\n>>> 步骤 3/4: 写入 Space Secrets ...")
    for key in SECRET_KEYS:
        value = os.environ[key]
        add_space_secret(
            repo_id=space_id,
            key=key,
            value=value,
            token=token,
        )
        print(f"  [OK] {key}")
    print("[OK] Secrets 写入完成")

    # ---- 3.4 重启 Space ----
    print(f"\n>>> 步骤 4/4: 重启 Space 触发构建 ...")
    restart_space(repo_id=space_id, token=token)
    print("[OK] Space 已触发重启，等待构建完成")

    space_url = f"https://huggingface.co/spaces/{space_id}"
    app_url = f"https://{space_id.replace('/', '-')}.hf.space"
    print(f"\n=== 部署完成 ===")
    print(f"构建状态:  {space_url}")
    print(f"应用地址:  {app_url}")
    print(f"健康检查:  curl {app_url}/health")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    project_root = Path(__file__).resolve().parent.parent
    dotenv_path = project_root / ".env"

    print("=" * 56)
    print(f"  HF Space 一键部署: tg-bot-server")
    print("=" * 56)

    load_dotenv(dotenv_path)
    print(f"  目标 Space: {os.environ.get('HF_SPACE_ID', '???')}")
    validate_env()
    deploy()


if __name__ == "__main__":
    main()
