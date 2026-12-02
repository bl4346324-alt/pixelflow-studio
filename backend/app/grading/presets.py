"""内置 5 套精选调色方案 (FR-201) 与截图无艺术调色配置。"""

from __future__ import annotations

from .schema import (
    ColorBalanceParams,
    ColorBalanceZone,
    GradingParams,
    HSLChannel,
    HSLParams,
    PresetCard,
    RGBCurveParams,
)

BUILTIN_PRESETS: dict[str, PresetCard] = {
    "airy_japanese": PresetCard(
        id="airy_japanese",
        name="日系空气感",
        subtitle="Airy Japanese",
        description="低反差、高明度、阴影微青蓝、柔和保护清透肤色。",
        recommended_categories=["人像", "街拍", "宠物"],
        lut_id="airy_japanese",
        default_params=GradingParams(
            preset_id="airy_japanese",
            preset_name="日系空气感",
            temperature=-4.0,
            tint=2.0,
            exposure=0.22,
            contrast=-10.0,
            highlights=-22.0,
            shadows=28.0,
            whites=6.0,
            blacks=14.0,
            vibrance=8.0,
            saturation=-8.0,
            clarity=-6.0,
            sharpening=12.0,
            grain=4.0,
            rgb_curve=RGBCurveParams(
                master=[(0, 12), (64, 72), (128, 136), (192, 198), (255, 250)],
                blue=[(0, 8), (128, 132), (255, 255)],
            ),
            color_balance=ColorBalanceParams(
                shadows=ColorBalanceZone(cyan_red=-6.0, magenta_green=3.0, yellow_blue=9.0),
                midtones=ColorBalanceZone(cyan_red=2.0, magenta_green=0.0, yellow_blue=3.0),
                highlights=ColorBalanceZone(cyan_red=3.0, magenta_green=1.0, yellow_blue=2.0),
            ),
            hsl=HSLParams(
                oranges=HSLChannel(hue=2.0, saturation=-6.0, luminance=10.0),
                blues=HSLChannel(hue=-6.0, saturation=-10.0, luminance=8.0),
            ),
            lut_id="airy_japanese",
            lut_intensity=0.65,
            skin_protection=0.80,
        ),
    ),
    "kodak_portra": PresetCard(
        id="kodak_portra",
        name="柯达胶片感 (Portra)",
        subtitle="Kodak Portra 400",
        description="暖调奶油高光、柔和色彩过渡、微颗粒胶片质感。",
        recommended_categories=["人像", "美食", "宠物"],
        lut_id="kodak_portra",
        default_params=GradingParams(
            preset_id="kodak_portra",
            preset_name="柯达胶片感 (Portra)",
            temperature=9.0,
            tint=3.0,
            exposure=0.10,
            contrast=6.0,
            highlights=-16.0,
            shadows=16.0,
            whites=-4.0,
            blacks=8.0,
            vibrance=12.0,
            saturation=4.0,
            clarity=4.0,
            sharpening=16.0,
            grain=18.0,
            rgb_curve=RGBCurveParams(
                master=[(0, 6), (64, 62), (128, 130), (192, 196), (255, 248)],
                red=[(0, 0), (128, 133), (255, 255)],
                blue=[(0, 4), (128, 124), (255, 248)],
            ),
            color_balance=ColorBalanceParams(
                shadows=ColorBalanceZone(cyan_red=-2.0, magenta_green=3.0, yellow_blue=3.0),
                midtones=ColorBalanceZone(cyan_red=5.0, magenta_green=1.0, yellow_blue=-4.0),
                highlights=ColorBalanceZone(cyan_red=8.0, magenta_green=2.0, yellow_blue=-9.0),
            ),
            hsl=HSLParams(
                reds=HSLChannel(hue=4.0, saturation=4.0, luminance=4.0),
                oranges=HSLChannel(hue=3.0, saturation=6.0, luminance=6.0),
                greens=HSLChannel(hue=-6.0, saturation=-12.0, luminance=2.0),
            ),
            lut_id="kodak_portra",
            lut_intensity=0.72,
            skin_protection=0.75,
        ),
    ),
    "vivid_landscape": PresetCard(
        id="vivid_landscape",
        name="通透风光 (Vivid)",
        subtitle="Vivid Landscape",
        description="增强局部微反差，定向提升天空蓝与植被绿的通透度。",
        recommended_categories=["自然风光"],
        lut_id="vivid_landscape",
        default_params=GradingParams(
            preset_id="vivid_landscape",
            preset_name="通透风光 (Vivid)",
            temperature=2.0,
            tint=0.0,
            exposure=0.05,
            contrast=14.0,
            highlights=-28.0,
            shadows=24.0,
            whites=10.0,
            blacks=-8.0,
            vibrance=26.0,
            saturation=10.0,
            clarity=22.0,
            sharpening=28.0,
            grain=0.0,
            rgb_curve=RGBCurveParams(
                master=[(0, 0), (64, 58), (128, 128), (192, 198), (255, 255)],
            ),
            color_balance=ColorBalanceParams(
                shadows=ColorBalanceZone(cyan_red=-3.0, magenta_green=0.0, yellow_blue=4.0),
                highlights=ColorBalanceZone(cyan_red=3.0, magenta_green=0.0, yellow_blue=-3.0),
            ),
            hsl=HSLParams(
                greens=HSLChannel(hue=6.0, saturation=16.0, luminance=6.0),
                cyans=HSLChannel(hue=-4.0, saturation=14.0, luminance=-4.0),
                blues=HSLChannel(hue=-4.0, saturation=20.0, luminance=-8.0),
            ),
            lut_id="vivid_landscape",
            lut_intensity=0.68,
            skin_protection=0.40,
        ),
    ),
    "black_gold": PresetCard(
        id="black_gold",
        name="黑金电影感",
        subtitle="Black Gold Cinema",
        description="高对比、压暗中间调，橙青冷暖撞色 HSL 偏移。",
        recommended_categories=["街拍"],
        lut_id="black_gold",
        default_params=GradingParams(
            preset_id="black_gold",
            preset_name="黑金电影感",
            temperature=6.0,
            tint=-2.0,
            exposure=-0.10,
            contrast=22.0,
            highlights=-18.0,
            shadows=-10.0,
            whites=-6.0,
            blacks=-14.0,
            vibrance=-6.0,
            saturation=-12.0,
            clarity=24.0,
            sharpening=24.0,
            grain=10.0,
            rgb_curve=RGBCurveParams(
                master=[(0, 0), (64, 50), (128, 118), (192, 194), (255, 250)],
                red=[(0, 0), (128, 130), (255, 255)],
                blue=[(0, 6), (128, 122), (255, 240)],
            ),
            color_balance=ColorBalanceParams(
                shadows=ColorBalanceZone(cyan_red=-12.0, magenta_green=2.0, yellow_blue=14.0),
                midtones=ColorBalanceZone(cyan_red=4.0, magenta_green=0.0, yellow_blue=-6.0),
                highlights=ColorBalanceZone(cyan_red=12.0, magenta_green=3.0, yellow_blue=-14.0),
            ),
            hsl=HSLParams(
                oranges=HSLChannel(hue=-4.0, saturation=18.0, luminance=4.0),
                yellows=HSLChannel(hue=-14.0, saturation=10.0, luminance=0.0),
                greens=HSLChannel(hue=22.0, saturation=-45.0, luminance=-12.0),
                blues=HSLChannel(hue=-10.0, saturation=12.0, luminance=-14.0),
            ),
            lut_id="black_gold",
            lut_intensity=0.78,
            skin_protection=0.55,
        ),
    ),
    "bw_contrast": PresetCard(
        id="bw_contrast",
        name="高反差人文黑白",
        subtitle="High Contrast B&W",
        description="分通道黑白转换，拉大 S 型银盐对比度曲线。",
        recommended_categories=["街拍", "人像"],
        lut_id="bw_contrast",
        default_params=GradingParams(
            preset_id="bw_contrast",
            preset_name="高反差人文黑白",
            is_grayscale=True,
            temperature=0.0,
            tint=0.0,
            exposure=0.0,
            contrast=28.0,
            highlights=-12.0,
            shadows=-14.0,
            whites=16.0,
            blacks=-18.0,
            vibrance=0.0,
            saturation=-100.0,
            clarity=26.0,
            sharpening=28.0,
            grain=22.0,
            rgb_curve=RGBCurveParams(
                master=[(0, 0), (56, 38), (128, 128), (200, 218), (255, 255)],
            ),
            lut_id="bw_contrast",
            lut_intensity=0.80,
            skin_protection=0.35,
        ),
    ),
}

SCREENSHOT_CLEAN_PRESET = GradingParams(
    preset_id="screenshot_clean",
    preset_name="文档与截图原色锐化",
    skip_artistic_grading=True,
    sharpening=18.0,
    lut_id=None,
    lut_intensity=0.0,
    skin_protection=0.0,
    ai_notes=["识别为截图与文档，跳过艺术滤镜并仅执行轻度锐化。"],
)


def list_preset_cards() -> list[PresetCard]:
    return list(BUILTIN_PRESETS.values())


def get_preset_params(preset_id: str) -> GradingParams:
    if preset_id == "screenshot_clean":
        return SCREENSHOT_CLEAN_PRESET.model_copy(deep=True)
    card = BUILTIN_PRESETS.get(preset_id)
    if card is None:
        card = BUILTIN_PRESETS["airy_japanese"]
    return card.default_params.model_copy(deep=True)
