# -*- coding: utf-8 -*-
"""Generate a single batched ES3 ExtendScript (.jsx) for Adobe Illustrator 2024 from per-stem metadata."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def ai_path(p: Path) -> str:
    return str(p).replace("\\", "/")


def load_metas(work_dir: Path, include_warned: bool) -> list[dict]:
    in_4x = work_dir / "inputs_4x"
    metas = []
    for mp in sorted(in_4x.glob("*_meta.json")):
        m = json.loads(mp.read_text(encoding="utf-8"))
        if m.get("gradient_warning") and not include_warned:
            continue
        if not m.get("clean_4x_png") or not Path(m["clean_4x_png"]).exists():
            continue
        metas.append(m)
    return metas


def generate_trace_jsx(work_dir: Path, metas: list[dict], with_intermediate_exports: bool = False) -> Path:
    m1_dir = work_dir / "method1_illustrator"
    m1_dir.mkdir(parents=True, exist_ok=True)

    sample_objs = []
    for m in metas:
        max_c = max(4, min(16, int(m.get("unique_color_count", 4)) + 2))
        sample_objs.append(
            f'        {{ stem: "{m["stem"]}", w4: {m["w4"]}, h4: {m["h4"]}, pad: {m["pad"]}, '
            f'maxColors: {max_c}, inPng: "{ai_path(Path(m["clean_4x_png"]))}" }}'
        )
    samples_js = ",\n".join(sample_objs)
    m1_js = ai_path(m1_dir)
    interm_js = "true" if with_intermediate_exports else "false"

    jsx = f"""// Auto-generated ES3 ExtendScript for Adobe Illustrator 2024 (single-batch trace)
#target illustrator

(function () {{
    var OUT_DIR = "{m1_js}";
    var REPORT_PATH = OUT_DIR + "/illustrator_report.tsv";
    var WITH_INTERMEDIATE = {interm_js};
    var SAMPLES = [
{samples_js}
    ];

    function pad2(n) {{
        var s = Math.round(n).toString(16);
        return s.length < 2 ? "0" + s : s;
    }}

    function colorKey(c) {{
        if (!c) return "";
        if (c.typename === "RGBColor") {{
            return "#" + pad2(c.red) + pad2(c.green) + pad2(c.blue);
        }}
        if (c.typename === "GrayColor") {{
            var v = Math.round(255 * (1 - c.gray / 100));
            return "#" + pad2(v) + pad2(v) + pad2(v);
        }}
        return c.typename;
    }}

    function isNearWhite(c) {{
        if (!c) return false;
        if (c.typename === "RGBColor") return c.red >= 248 && c.green >= 248 && c.blue >= 248;
        if (c.typename === "GrayColor") return c.gray <= 3;
        return false;
    }}

    function collectDocStats(doc) {{
        var pathCount = doc.pathItems.length;
        var compCount = doc.compoundPathItems.length;
        var anchorCount = 0;
        var cmap = {{}};
        var cols = [];
        var i, p, k;
        for (i = 0; i < pathCount; i++) {{
            p = doc.pathItems[i];
            try {{ anchorCount += p.pathPoints.length; }} catch (e1) {{}}
            try {{
                if (p.filled && p.fillColor) {{
                    k = colorKey(p.fillColor);
                    if (k && !cmap[k]) {{ cmap[k] = true; cols.push(k); }}
                }}
            }} catch (e2) {{}}
        }}
        return {{ pathCount: pathCount, compCount: compCount, anchorCount: anchorCount, colorCount: cols.length, colors: cols.join(",") }};
    }}

    function exportPng24(doc, outPath) {{
        var opts = new ExportOptionsPNG24();
        opts.transparency = true;
        opts.antiAliasing = true;
        opts.artBoardClipping = true;
        opts.horizontalScale = 300;
        opts.verticalScale = 300;
        doc.exportFile(new File(outPath), ExportType.PNG24, opts);
    }}

    function exportSvg(doc, outPath) {{
        var opts = new ExportOptionsSVG();
        try {{ opts.cssProperties = SVGCSSPropertyLocation.PRESENTATIONATTRIBUTES; }} catch (e1) {{}}
        try {{ opts.coordinatePrecision = 2; }} catch (e2) {{}}
        try {{ opts.embedRasterImages = false; }} catch (e3) {{}}
        doc.exportFile(new File(outPath), ExportType.SVG, opts);
    }}

    function saveAi(doc, outPath) {{
        var opts = new IllustratorSaveOptions();
        try {{ opts.compatibility = Compatibility.ILLUSTRATOR24; }} catch (e1) {{}}
        opts.pdfCompatible = true;
        opts.compressed = true;
        doc.saveAs(new File(outPath), opts);
    }}

    var rows = [];
    rows.push(["kind", "stem", "status", "elapsed_ms", "path_count", "compound_count", "anchor_count", "color_count", "colors", "white_removed"].join("\\t"));
    var oldLvl = app.userInteractionLevel;
    app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;

    try {{
        var i, item, t0, elapsed, doc, placed, traced, opts, grp, stats, whiteRemoved, pi, pObj, gb;
        for (i = 0; i < SAMPLES.length; i++) {{
            item = SAMPLES[i];
            whiteRemoved = 0;
            t0 = new Date().getTime();
            doc = null;
            try {{
                var preset = new DocumentPreset();
                preset.colorMode = DocumentColorSpace.RGB;
                preset.width = item.w4;
                preset.height = item.h4;
                preset.units = RulerUnits.Pixels;
                doc = app.documents.addDocument("Custom", preset, false);

                placed = doc.placedItems.add();
                placed.file = new File(item.inPng);
                placed.width = item.w4;
                placed.height = item.h4;
                placed.position = [0, item.h4];

                traced = placed.trace();
                opts = traced.tracing.tracingOptions;
                try {{ opts.tracingMode = TracingModeType.TRACINGMODECOLOR; }} catch (e) {{}}
                try {{ opts.fills = true; opts.strokes = false; }} catch (e) {{}}
                try {{ opts.ignoreWhite = true; }} catch (e) {{}}
                try {{ opts.maxColors = item.maxColors; }} catch (e) {{}}
                try {{ opts.colorFidelity = 100; }} catch (e) {{}}
                try {{ opts.pathFitting = 1.5; opts.noiseArea = 4; opts.cornerAngle = 20; }} catch (e) {{}}
                try {{ opts.tracingMethod = TracingMethodType.TRACINGMETHODOVERLAPPING; }} catch (e) {{}}

                app.redraw();
                grp = traced.tracing.expandTracing();

                var abArea4 = item.w4 * item.h4;
                for (pi = doc.pathItems.length - 1; pi >= 0; pi--) {{
                    pObj = doc.pathItems[pi];
                    try {{
                        if (pObj.filled && isNearWhite(pObj.fillColor) && Math.abs(pObj.width * pObj.height) > 0.2 * abArea4) {{
                            pObj.remove();
                            whiteRemoved++;
                        }}
                    }} catch (e3) {{}}
                }}

                grp.resize(25, 25, true, true, true, true, 25, Transformation.CENTER);
                gb = grp.geometricBounds;
                doc.artboards[0].artboardRect = [gb[0] - item.pad, gb[1] + item.pad, gb[2] + item.pad, gb[3] - item.pad];

                elapsed = new Date().getTime() - t0;
                stats = collectDocStats(doc);
                exportSvg(doc, OUT_DIR + "/" + item.stem + "_ai_v2.svg");
                if (WITH_INTERMEDIATE) {{
                    saveAi(doc, OUT_DIR + "/" + item.stem + "_ai_v2.ai");
                    exportPng24(doc, OUT_DIR + "/" + item.stem + "_ai_v2_preview.png");
                }}
                rows.push(["method1_ai_v2", item.stem, "OK", elapsed, stats.pathCount, stats.compCount, stats.anchorCount, stats.colorCount, stats.colors, whiteRemoved].join("\\t"));
            }} catch (err) {{
                elapsed = new Date().getTime() - t0;
                rows.push(["method1_ai_v2", item.stem, "ERR:" + err, elapsed, 0, 0, 0, 0, "", 0].join("\\t"));
            }} finally {{
                if (doc) {{ try {{ doc.close(SaveOptions.DONOTSAVECHANGES); }} catch (ec) {{}} }}
            }}
        }}

        var rf = new File(REPORT_PATH);
        rf.encoding = "UTF-8";
        rf.open("w");
        rf.write(rows.join("\\n"));
        rf.close();
    }} finally {{
        app.userInteractionLevel = oldLvl;
    }}
    "DONE|" + (rows.length - 1);
}})();
"""
    out_jsx = work_dir / "trace_batch.jsx"
    out_jsx.write_text(jsx, encoding="utf-8")
    return out_jsx


def generate_save_ai_jsx(work_dir: Path, stroke_suffix: str) -> Path:
    v3_dir = work_dir / "v3_uniform_stroke"
    svgs = sorted(v3_dir.glob(f"*{stroke_suffix}.svg"))
    stems = [p.stem[: -len(stroke_suffix)] if p.stem.endswith(stroke_suffix) else p.stem for p in svgs]
    stems_js = ", ".join(f'"{s}"' for s in stems)
    v3_js = ai_path(v3_dir)

    jsx = f"""// Auto-generated ES3 ExtendScript: save v3 uniform-stroke SVGs as native Illustrator 2024 .ai files
#target illustrator

(function () {{
    var V3 = "{v3_js}";
    var STEMS = [{stems_js}];
    var oldLvl = app.userInteractionLevel;
    app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
    try {{
        var i, doc, opts;
        for (i = 0; i < STEMS.length; i++) {{
            doc = app.open(new File(V3 + "/" + STEMS[i] + "{stroke_suffix}.svg"));
            opts = new IllustratorSaveOptions();
            try {{ opts.compatibility = Compatibility.ILLUSTRATOR24; }} catch (e) {{}}
            opts.pdfCompatible = true;
            opts.compressed = true;
            doc.saveAs(new File(V3 + "/" + STEMS[i] + "{stroke_suffix}.ai"), opts);
            doc.close(SaveOptions.DONOTSAVECHANGES);
        }}
    }} finally {{
        app.userInteractionLevel = oldLvl;
    }}
    "DONE_SAVE_AI|" + STEMS.length;
}})();
"""
    out_jsx = work_dir / "save_v3_ai.jsx"
    out_jsx.write_text(jsx, encoding="utf-8")
    return out_jsx


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate single-batch Illustrator 2024 JSX from work-dir.")
    ap.add_argument("--work-dir", required=True, help="Working directory containing inputs_4x/*_meta.json.")
    ap.add_argument("--mode", choices=["trace", "save_ai"], default="trace")
    ap.add_argument("--stroke-suffix", default="_v3_stroke")
    ap.add_argument("--include-warned", action="store_true", help="Include items with gradient_warning=true.")
    ap.add_argument(
        "--with-intermediate-exports",
        action="store_true",
        default=False,
        help="Also save intermediate *_ai_v2.ai and 300%% *_ai_v2_preview.png during trace (slower; default is fast SVG-only).",
    )
    args = ap.parse_args()

    work_dir = Path(args.work_dir)
    if args.mode == "trace":
        metas = load_metas(work_dir, args.include_warned)
        out = generate_trace_jsx(work_dir, metas, with_intermediate_exports=args.with_intermediate_exports)
        print(f"Generated {out} for {len(metas)} items (with_intermediate_exports={args.with_intermediate_exports}).")
    else:
        out = generate_save_ai_jsx(work_dir, args.stroke_suffix)
        print(f"Generated {out}.")


if __name__ == "__main__":
    main()
