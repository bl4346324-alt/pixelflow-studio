"""标准化调色指令协议 (FR-203)：作为内置极速引擎 A 与 Photoshop Agent 引擎 B 的唯一输入契约。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ColorBalanceZone(BaseModel):
    """阴影/中间调/高光三区色彩平衡偏移，取值 [-50, 50]。"""

    cyan_red: float = Field(default=0.0, ge=-50.0, le=50.0)
    magenta_green: float = Field(default=0.0, ge=-50.0, le=50.0)
    yellow_blue: float = Field(default=0.0, ge=-50.0, le=50.0)


class ColorBalanceParams(BaseModel):
    shadows: ColorBalanceZone = Field(default_factory=ColorBalanceZone)
    midtones: ColorBalanceZone = Field(default_factory=ColorBalanceZone)
    highlights: ColorBalanceZone = Field(default_factory=ColorBalanceZone)


class HSLChannel(BaseModel):
    hue: float = Field(default=0.0, ge=-60.0, le=60.0)
    saturation: float = Field(default=0.0, ge=-100.0, le=100.0)
    luminance: float = Field(default=0.0, ge=-100.0, le=100.0)


class HSLParams(BaseModel):
    reds: HSLChannel = Field(default_factory=HSLChannel)
    oranges: HSLChannel = Field(default_factory=HSLChannel)
    yellows: HSLChannel = Field(default_factory=HSLChannel)
    greens: HSLChannel = Field(default_factory=HSLChannel)
    cyans: HSLChannel = Field(default_factory=HSLChannel)
    blues: HSLChannel = Field(default_factory=HSLChannel)
    purples: HSLChannel = Field(default_factory=HSLChannel)
    magentas: HSLChannel = Field(default_factory=HSLChannel)


class RGBCurveParams(BaseModel):
    """每条曲线由归一化的 [0..255] (input, output) 控制点组成。"""

    master: list[tuple[int, int]] = Field(default_factory=lambda: [(0, 0), (64, 64), (128, 128), (192, 192), (255, 255)])
    red: list[tuple[int, int]] = Field(default_factory=lambda: [(0, 0), (128, 128), (255, 255)])
    green: list[tuple[int, int]] = Field(default_factory=lambda: [(0, 0), (128, 128), (255, 255)])
    blue: list[tuple[int, int]] = Field(default_factory=lambda: [(0, 0), (128, 128), (255, 255)])


class GradingParams(BaseModel):
    """统一调色指令协议 `Grading JSON` (V1)。"""

    version: int = 1
    preset_id: str = "airy_japanese"
    preset_name: str = "日系空气感"
    skip_artistic_grading: bool = False
    is_grayscale: bool = False

    # 白平衡与影调曝光 (支持 AI 动态算参补偿)
    temperature: float = Field(default=0.0, ge=-50.0, le=50.0, description="色温冷暖 [-50冷, +50暖]")
    tint: float = Field(default=0.0, ge=-50.0, le=50.0, description="色调绿品 [-50绿, +50品]")
    exposure: float = Field(default=0.0, ge=-3.0, le=3.0, description="曝光 EV 补偿 [-3, +3]")
    contrast: float = Field(default=0.0, ge=-50.0, le=50.0, description="全局对比度 [-50, +50]")
    highlights: float = Field(default=0.0, ge=-100.0, le=100.0, description="高光恢复/提亮 [-100, +100]")
    shadows: float = Field(default=0.0, ge=-100.0, le=100.0, description="阴影提亮/压暗 [-100, +100]")
    whites: float = Field(default=0.0, ge=-100.0, le=100.0)
    blacks: float = Field(default=0.0, ge=-100.0, le=100.0)

    # 色彩与细节质感
    vibrance: float = Field(default=0.0, ge=-100.0, le=100.0, description="自然饱和度（自动避开高饱和肤色）")
    saturation: float = Field(default=0.0, ge=-100.0, le=100.0)
    clarity: float = Field(default=0.0, ge=-50.0, le=50.0, description="局部微反差/通透度")
    sharpening: float = Field(default=15.0, ge=0.0, le=100.0)
    grain: float = Field(default=0.0, ge=0.0, le=100.0, description="胶片微颗粒强度")

    # 高级曲线、分色、HSL 与 3D LUT
    rgb_curve: RGBCurveParams = Field(default_factory=RGBCurveParams)
    color_balance: ColorBalanceParams = Field(default_factory=ColorBalanceParams)
    hsl: HSLParams = Field(default_factory=HSLParams)
    lut_id: str | None = Field(default="airy_japanese", description="对应的 .cube 文件名（不含扩展名）")
    lut_intensity: float = Field(default=0.65, ge=0.0, le=1.0)

    # AI 动态算参保护与可解释性备注
    skin_protection: float = Field(default=0.6, ge=0.0, le=1.0, description="人脸/肤色保护权重")
    ai_adjustments: dict[str, float] = Field(default_factory=dict, description="AI 动态算参附加偏移明细")
    ai_notes: list[str] = Field(default_factory=list, description="AI 动态算参决策解释")


class PresetCard(BaseModel):
    """前端调色方案卡片元信息。"""

    id: str
    name: str
    subtitle: str
    description: str
    recommended_categories: list[str]
    lut_id: str | None
    default_params: GradingParams
