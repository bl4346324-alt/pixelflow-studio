"""Photoshop ExtendScript (`.jsx`) 动态编译器 (FR-302)：将标准 Grading JSON 编译为非破坏性调整图层脚本。"""

from __future__ import annotations

import json
from pathlib import Path

from app.core import get_luts_dir
from app.grading import GradingParams


def _js_str(value: str | Path) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _clamp_int(val: float, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(round(val))))


def compile_grading_to_jsx(
    params: GradingParams,
    *,
    original_path: Path,
    output_psd_path: Path,
    output_jpg_path: Path,
    luts_dir: Path | None = None,
    status_file_path: Path | None = None,
) -> str:
    """
    将 `GradingParams` 编译为 Photoshop ExtendScript (ES3 兼容 `.jsx`)。

    安全与图层规范：
    1. 原图路径与输出路径强制隔离，禁止保存覆盖原图；
    2. 锁定背景原图图层；
    3. 依次创建非破坏性调整图层：曝光度 -> 曲线 -> 色彩平衡 -> 色相/饱和度 -> 颜色查找 (3D LUT)；
    4. 另存 `.psd` 工程文件至 `.pixelflow/projects/` 并导出高清预览 JPG 至 `.pixelflow/renders/`。
    """
    orig_resolved = original_path.resolve()
    psd_resolved = output_psd_path.resolve()
    jpg_resolved = output_jpg_path.resolve()

    if psd_resolved == orig_resolved or jpg_resolved == orig_resolved:
        raise PermissionError("Refusing to compile JSX that writes onto original photo path")

    lut_path_str = ""
    if params.lut_id and not params.skip_artistic_grading:
        candidate = (luts_dir or get_luts_dir()) / f"{params.lut_id}.cube"
        if candidate.is_file():
            lut_path_str = str(candidate.resolve())

    # 将 GradingParams 映射到 PS 调整图层参数
    exposure_ev = round(float(params.exposure), 3)
    master_curve = [[int(x), int(y)] for x, y in params.rgb_curve.master]
    red_curve = [[int(x), int(y)] for x, y in params.rgb_curve.red]
    green_curve = [[int(x), int(y)] for x, y in params.rgb_curve.green]
    blue_curve = [[int(x), int(y)] for x, y in params.rgb_curve.blue]

    cb = params.color_balance
    cb_shadows = [
        _clamp_int(cb.shadows.cyan_red * 2.0, -100, 100),
        _clamp_int(cb.shadows.magenta_green * 2.0, -100, 100),
        _clamp_int(cb.shadows.yellow_blue * 2.0, -100, 100),
    ]
    cb_midtones = [
        _clamp_int(cb.midtones.cyan_red * 2.0, -100, 100),
        _clamp_int(cb.midtones.magenta_green * 2.0, -100, 100),
        _clamp_int(cb.midtones.yellow_blue * 2.0, -100, 100),
    ]
    cb_highlights = [
        _clamp_int(cb.highlights.cyan_red * 2.0, -100, 100),
        _clamp_int(cb.highlights.magenta_green * 2.0, -100, 100),
        _clamp_int(cb.highlights.yellow_blue * 2.0, -100, 100),
    ]

    master_sat = -100 if params.is_grayscale else _clamp_int(params.saturation, -100, 100)
    lut_opacity = _clamp_int(params.lut_intensity * 100.0, 0, 100)
    status_path_js = _js_str(status_file_path.resolve()) if status_file_path else '""'

    # 生成纯 ES3 兼容 ExtendScript
    lines: list[str] = [
        "// PixelFlow Studio Auto-Generated Photoshop ExtendScript (FR-302)",
        "#target photoshop",
        "app.displayDialogs = DialogModes.NO;",
        "",
        "(function () {",
        f"    var originalPath = {_js_str(orig_resolved)};",
        f"    var outputPsdPath = {_js_str(psd_resolved)};",
        f"    var outputJpgPath = {_js_str(jpg_resolved)};",
        f"    var lutCubePath = {_js_str(lut_path_str)};",
        f"    var statusPath = {status_path_js};",
        f"    var presetName = {_js_str(params.preset_name)};",
        "",
        "    var origFile = new File(originalPath);",
        "    var psdFile = new File(outputPsdPath);",
        "    var jpgFile = new File(outputJpgPath);",
        "",
        "    // FR-303 原图绝对只读安全护栏",
        "    if (origFile.fsName === psdFile.fsName || origFile.fsName === jpgFile.fsName) {",
        '        throw new Error("SECURITY_VIOLATION: Output path matches read-only original file.");',
        "    }",
        "    if (!origFile.exists) {",
        '        throw new Error("Original file not found: " + originalPath);',
        "    }",
        "",
        "    function writeStatus(ok, message) {",
        "        if (!statusPath) { return; }",
        "        var sf = new File(statusPath);",
        '        sf.encoding = "UTF-8";',
        '        if (sf.open("w")) {',
        '            sf.write(ok ? "OK:" + message : "ERR:" + message);',
        "            sf.close();",
        "        }",
        "    }",
        "",
        "    function c2t(c) { return charIDToTypeID(c); }",
        "    function s2t(s) { return stringIDToTypeID(s); }",
        "",
        "    function addAdjustmentLayer(nameStr, typeKey, typeDesc) {",
        "        var desc = new ActionDescriptor();",
        "        var ref = new ActionReference();",
        '        ref.putClass(c2t("AdjL"));',
        '        desc.putReference(c2t("null"), ref);',
        "        var adjDesc = new ActionDescriptor();",
        "        adjDesc.putObject(c2t(\"Type\"), typeKey, typeDesc);",
        '        desc.putObject(c2t("Usng"), c2t("AdjL"), adjDesc);',
        '        executeAction(c2t("Mk  "), desc, DialogModes.NO);',
        "        app.activeDocument.activeLayer.name = nameStr;",
        "        return app.activeDocument.activeLayer;",
        "    }",
        "",
        "    function createExposureLayer(ev) {",
        "        var desc = new ActionDescriptor();",
        '        desc.putEnumerated(s2t("presetKind"), s2t("presetKindType"), s2t("presetKindCustom"));',
        '        desc.putDouble(s2t("exposure"), ev);',
        '        desc.putDouble(s2t("offset"), 0.0);',
        '        desc.putDouble(s2t("gammaCorrection"), 1.0);',
        '        return addAdjustmentLayer("PixelFlow 曝光度", s2t("exposure"), desc);',
        "    }",
        "",
        "    function buildCurveItem(channelId, pts) {",
        "        var item = new ActionDescriptor();",
        "        var ref = new ActionReference();",
        '        ref.putEnumerated(c2t("Chnl"), c2t("Chnl"), channelId);',
        '        item.putReference(c2t("Chnl"), ref);',
        "        var ptList = new ActionList();",
        "        var i;",
        "        for (i = 0; i < pts.length; i++) {",
        "            var pDesc = new ActionDescriptor();",
        '            pDesc.putDouble(c2t("Hrzn"), pts[i][0]);',
        '            pDesc.putDouble(c2t("Vrtc"), pts[i][1]);',
        '            ptList.putObject(c2t("Pnt "), pDesc);',
        "        }",
        '        item.putList(c2t("Crv "), ptList);',
        "        return item;",
        "    }",
        "",
        "    function createCurvesLayer(mPts, rPts, gPts, bPts) {",
        "        var desc = new ActionDescriptor();",
        '        desc.putEnumerated(s2t("presetKind"), s2t("presetKindType"), s2t("presetKindCustom"));',
        "        var adjList = new ActionList();",
        '        adjList.putObject(c2t("CrvA"), buildCurveItem(c2t("Cmps"), mPts));',
        '        adjList.putObject(c2t("CrvA"), buildCurveItem(c2t("Rd  "), rPts));',
        '        adjList.putObject(c2t("CrvA"), buildCurveItem(c2t("Grn "), gPts));',
        '        adjList.putObject(c2t("CrvA"), buildCurveItem(c2t("Bl  "), bPts));',
        '        desc.putList(c2t("Adjs"), adjList);',
        '        return addAdjustmentLayer("PixelFlow 曲线", c2t("Crvs"), desc);',
        "    }",
        "",
        "    function putTriplet(desc, key, arr) {",
        "        var list = new ActionList();",
        "        list.putInteger(arr[0]);",
        "        list.putInteger(arr[1]);",
        "        list.putInteger(arr[2]);",
        "        desc.putList(key, list);",
        "    }",
        "",
        "    function createColorBalanceLayer(shd, mid, hgh) {",
        "        var desc = new ActionDescriptor();",
        '        putTriplet(desc, c2t("ShdL"), shd);',
        '        putTriplet(desc, c2t("MdtL"), mid);',
        '        putTriplet(desc, c2t("HghL"), hgh);',
        '        desc.putBoolean(c2t("PrsL"), true);',
        '        return addAdjustmentLayer("PixelFlow 色彩平衡", c2t("ClrB"), desc);',
        "    }",
        "",
        "    function createHueSaturationLayer(satVal) {",
        "        var desc = new ActionDescriptor();",
        '        desc.putEnumerated(s2t("presetKind"), s2t("presetKindType"), s2t("presetKindCustom"));',
        '        desc.putBoolean(c2t("Clrz"), false);',
        "        var list = new ActionList();",
        "        var adj = new ActionDescriptor();",
        '        adj.putInteger(c2t("H   "), 0);',
        '        adj.putInteger(c2t("Strt"), satVal);',
        '        adj.putInteger(c2t("Lght"), 0);',
        '        list.putObject(c2t("Hst2"), adj);',
        '        desc.putList(c2t("Adjs"), list);',
        '        return addAdjustmentLayer("PixelFlow 色相/饱和度", c2t("HStr"), desc);',
        "    }",
        "",
        "    function createColorLookupLayer(cubePath, opacityPct) {",
        "        var lutFile = new File(cubePath);",
        "        if (!lutFile.exists) { return null; }",
        '        lutFile.encoding = "BINARY";',
        '        if (!lutFile.open("r")) { throw new Error("Cannot read LUT file: " + cubePath); }',
        "        var lutData = \"\";",
        "        try {",
        "            lutData = lutFile.read();",
        "        } finally {",
        "            lutFile.close();",
        "        }",
        "        var mkDesc = new ActionDescriptor();",
        "        var mkRef = new ActionReference();",
        '        mkRef.putClass(c2t("AdjL"));',
        '        mkDesc.putReference(c2t("null"), mkRef);',
        "        var typeDesc = new ActionDescriptor();",
        '        typeDesc.putClass(c2t("Type"), s2t("colorLookup"));',
        '        mkDesc.putObject(c2t("Usng"), c2t("AdjL"), typeDesc);',
        '        executeAction(c2t("Mk  "), mkDesc, DialogModes.NO);',
        "        var setDesc = new ActionDescriptor();",
        "        var setRef = new ActionReference();",
        '        setRef.putEnumerated(c2t("AdjL"), c2t("Ordn"), c2t("Trgt"));',
        '        setDesc.putReference(c2t("null"), setRef);',
        "        var lutDesc = new ActionDescriptor();",
        '        lutDesc.putEnumerated(s2t("lookupType"), s2t("colorLookupType"), s2t("3DLUT"));',
        '        lutDesc.putString(s2t("name"), lutFile.name);',
        '        lutDesc.putEnumerated(s2t("LUTFormat"), s2t("LUTFormatType"), s2t("LUTFormatCUBE"));',
        '        lutDesc.putData(s2t("LUT3DFileData"), lutData);',
        '        lutDesc.putString(s2t("LUT3DFileName"), lutFile.fsName);',
        '        setDesc.putObject(c2t("T   "), s2t("colorLookup"), lutDesc);',
        '        executeAction(c2t("setd"), setDesc, DialogModes.NO);',
        "        var layer = app.activeDocument.activeLayer;",
        '        layer.name = "PixelFlow 3D LUT (" + presetName + ")";',
        "        layer.opacity = opacityPct;",
        "        return layer;",
        "    }",
        "",
        "    var doc = null;",
        "    try {",
        "        doc = app.open(origFile);",
        "        if (doc.layers.length > 0) {",
        "            doc.activeLayer = doc.layers[doc.layers.length - 1];",
        "            if (!doc.activeLayer.isBackgroundLayer) {",
        "                doc.activeLayer.allLocked = true;",
        "            }",
        "        }",
        "",
        f"        if ({'true' if not params.skip_artistic_grading else 'false'}) {{",
        f"            createExposureLayer({exposure_ev});",
        f"            createCurvesLayer({json.dumps(master_curve)}, {json.dumps(red_curve)}, {json.dumps(green_curve)}, {json.dumps(blue_curve)});",
        f"            createColorBalanceLayer({json.dumps(cb_shadows)}, {json.dumps(cb_midtones)}, {json.dumps(cb_highlights)});",
        f"            createHueSaturationLayer({master_sat});",
        f"            if (lutCubePath && {lut_opacity} > 0) {{",
        f"                createColorLookupLayer(lutCubePath, {lut_opacity});",
        "            }",
        "        }",
        "",
        "        if (!psdFile.parent.exists) { psdFile.parent.create(); }",
        "        if (!jpgFile.parent.exists) { jpgFile.parent.create(); }",
        "",
        "        var psdOpts = new PhotoshopSaveOptions();",
        "        psdOpts.layers = true;",
        "        psdOpts.embedColorProfile = true;",
        "        doc.saveAs(psdFile, psdOpts, true, Extension.LOWERCASE);",
        "",
        "        var jpgDoc = doc.duplicate();",
        "        jpgDoc.flatten();",
        "        if (jpgDoc.bitsPerChannel !== BitsPerChannelType.EIGHT) {",
        "            jpgDoc.bitsPerChannel = BitsPerChannelType.EIGHT;",
        "        }",
        "        var jpgOpts = new JPEGSaveOptions();",
        "        jpgOpts.quality = 10;",
        "        jpgOpts.embedColorProfile = true;",
        "        jpgDoc.saveAs(jpgFile, jpgOpts, true, Extension.LOWERCASE);",
        "        jpgDoc.close(SaveOptions.DONOTSAVECHANGES);",
        "",
        "        doc.close(SaveOptions.DONOTSAVECHANGES);",
        "        doc = null;",
        '        writeStatus(true, psdFile.fsName);',
        "    } catch (err) {",
        "        if (doc !== null) {",
        "            try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (e2) {}",
        "        }",
        '        var errDetail = String(err) + (err && err.line ? " [line " + err.line + "]" : "");',
        "        writeStatus(false, errDetail);",
        "        throw err;",
        "    }",
        "})();",
    ]
    return "\n".join(lines) + "\n"
