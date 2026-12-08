"""`.pixelflow/config.yaml` 配置管理：支持默认场景分类规则、阈值及用户自定义规则 (FR-105)。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator


class CategoryRule(BaseModel):
    """单条场景分类规则与默认调色绑定。"""

    name: str = Field(..., min_length=1, max_length=64, description="分类名称，如 人像 / 自然风光")
    folder_name: str = Field(..., min_length=1, max_length=128, description="物理归档相对路径（非年月模式时直接相对根目录）")
    prompts: list[str] = Field(default_factory=list, min_length=1, description="CLIP/SigLIP 匹配的提示词列表（支持中英文）")
    default_preset: str = Field(default="airy_japanese", description="该分类绑定的默认调色预设 ID")
    use_year_month: bool = Field(default=True, description="是否按 EXIF YYYY-MM 子目录归档")
    hide_from_timeline: bool = Field(default=False, description="是否默认在主时间轴隐藏（如截图与文档）")
    skip_artistic_grading: bool = Field(default=False, description="是否跳过艺术调色仅轻度锐化")
    builtin: bool = Field(default=False, description="是否内置基础分类")

    @field_validator("folder_name")
    @classmethod
    def validate_folder_name(cls, v: str) -> str:
        clean = v.strip().strip("/\\")
        if not clean or ".." in Path(clean).parts or clean.startswith(".pixelflow"):
            raise ValueError(f"Invalid folder_name: {v}")
        return clean


class IgnoredSdDevice(BaseModel):
    """已忽略自动导入的外部存储设备指纹记录。"""

    card_fingerprint: str = Field(..., min_length=1, max_length=256)
    label: str = ""
    device_model: str = ""
    ignored_at: str = ""


class SdImportConfig(BaseModel):
    """SD 卡 / 可移动存储插入自动去重导入与 AI 初筛配置。"""

    enabled: bool = True
    scan_scope: Literal["dcim_only", "all_removable"] = "dcim_only"
    auto_culling_after_import: bool = True
    poll_interval_seconds: float = Field(default=1.5, ge=0.5, le=10.0)
    include_non_removable_usb: bool = False
    ignored_devices: list[IgnoredSdDevice] = Field(default_factory=list)


class AppConfig(BaseModel):
    """图库运行时配置（对应 `.pixelflow/config.yaml`）。"""

    version: int = 1
    confidence_threshold: float = Field(default=0.45, ge=0.05, le=0.95)
    face_area_threshold: float = Field(default=0.025, ge=0.002, le=0.5)
    face_score_threshold: float = Field(default=0.65, ge=0.2, le=0.99)
    pending_folder: str = Field(default="待确认", min_length=1)
    default_engine: Literal["builtin", "agent_ps"] = "builtin"
    ps_timeout_seconds: int = Field(default=30, ge=5, le=300)
    watch_debounce_seconds: float = Field(default=0.6, ge=0.1, le=10.0)
    blur_threshold: float = Field(default=25.0, ge=1.0, le=90.0)
    burst_max_seconds: float = Field(default=8.0, ge=0.5, le=60.0)
    burst_min_similarity: float = Field(default=0.88, ge=0.5, le=0.999)
    sd_auto_import: SdImportConfig = Field(default_factory=SdImportConfig)
    categories: list[CategoryRule] = Field(default_factory=list)


def default_categories() -> list[CategoryRule]:
    """返回默认 6 类内置场景配置（含宠物）。"""
    return [
        CategoryRule(
            name="人像",
            folder_name="人像",
            prompts=[
                "a portrait photo of a person, human face, people posing",
                "人像摄影，人物特写，半身人像或全身人像照片",
            ],
            default_preset="airy_japanese",
            use_year_month=True,
            hide_from_timeline=False,
            skip_artistic_grading=False,
            builtin=True,
        ),
        CategoryRule(
            name="自然风光",
            folder_name="自然风光",
            prompts=[
                "natural landscape photography, mountains, ocean, sunset, sky, forest, lake, waterfall, flowers",
                "自然风光摄影，山川湖海，瀑布溪流，日出日落，蓝天白云，森林茶园，花草树木",
            ],
            default_preset="vivid_landscape",
            use_year_month=True,
            hide_from_timeline=False,
            skip_artistic_grading=False,
            builtin=True,
        ),
        CategoryRule(
            name="街拍",
            folder_name="街拍",
            prompts=[
                "urban street photography, city street, architecture, storefront sign, pedestrians, night street lights",
                "城市街拍，街头人文纪实，店铺招牌建筑，夜晚街道霓虹",
            ],
            default_preset="black_gold",
            use_year_month=True,
            hide_from_timeline=False,
            skip_artistic_grading=False,
            builtin=True,
        ),
        CategoryRule(
            name="美食",
            folder_name="美食",
            prompts=[
                "delicious food photography, plated meal on a table, coffee cup, dessert, dish",
                "美食摄影，精致菜肴，餐桌食物，咖啡甜点，饮品美食",
            ],
            default_preset="kodak_portra",
            use_year_month=True,
            hide_from_timeline=False,
            skip_artistic_grading=False,
            builtin=True,
        ),
        CategoryRule(
            name="宠物",
            folder_name="宠物",
            prompts=[
                "a photo of a dog, cat, pet, or domestic animal",
                "宠物照片，小狗、小猫、猫咪狗狗日常摄影",
            ],
            default_preset="kodak_portra",
            use_year_month=True,
            hide_from_timeline=False,
            skip_artistic_grading=False,
            builtin=True,
        ),
        CategoryRule(
            name="截图与文档",
            folder_name="归档/截图与文档",
            prompts=[
                "a mobile phone screenshot, computer UI window, chat messages, document scan, webpage text",
                "手机屏幕截图，电脑软件界面截图，微信聊天截图，电子文档表格或文字页面",
            ],
            default_preset="screenshot_clean",
            use_year_month=False,
            hide_from_timeline=True,
            skip_artistic_grading=True,
            builtin=True,
        ),
    ]


def build_default_config() -> AppConfig:
    return AppConfig(categories=default_categories())


def ensure_builtin_categories(cfg: AppConfig, *, sync_prompts: bool = False) -> bool:
    """补齐新增内置默认分类，并按需同步内置规则默认提示词。"""
    changed = False
    existing_by_name = {c.name: c for c in cfg.categories}

    for rule in default_categories():
        existing = existing_by_name.get(rule.name)
        if existing is None:
            insert_idx = next(
                (i for i, item in enumerate(cfg.categories) if item.hide_from_timeline),
                len(cfg.categories),
            )
            cloned = rule.model_copy(deep=True)
            cfg.categories.insert(insert_idx, cloned)
            existing_by_name[rule.name] = cloned
            changed = True
        elif sync_prompts and existing.builtin and existing.prompts != rule.prompts:
            existing.prompts = list(rule.prompts)
            changed = True

    return changed


def load_config(config_path: Path) -> AppConfig:
    """加载配置文件；若不存在则自动写入默认配置，并补齐新增内置分类。"""
    if not config_path.exists():
        cfg = build_default_config()
        save_config(cfg, config_path)
        return cfg

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    cfg = AppConfig.model_validate(raw)
    if not cfg.categories:
        cfg.categories = default_categories()
        save_config(cfg, config_path)
    elif ensure_builtin_categories(cfg, sync_prompts=False):
        save_config(cfg, config_path)
    return cfg


def save_config(cfg: AppConfig, config_path: Path) -> None:
    """将配置原子写回 `.pixelflow/config.yaml`。"""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix(".yaml.tmp")
    payload = cfg.model_dump(mode="json")
    tmp_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, indent=2),
        encoding="utf-8",
    )
    tmp_path.replace(config_path)


def get_category_rule(cfg: AppConfig, category_name: str) -> CategoryRule | None:
    for rule in cfg.categories:
        if rule.name == category_name:
            return rule
    return None
