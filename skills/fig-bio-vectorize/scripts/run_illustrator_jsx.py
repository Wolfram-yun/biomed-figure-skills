# -*- coding: utf-8 -*-
"""Hands-free Adobe Illustrator 2024 .jsx runner with registry discovery, hard timeout, and safe auto-quit."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path


def discover_illustrator_exe() -> str | None:
    """Discover Illustrator.exe dynamically from Windows Registry (zero hardcoded install paths)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Illustrator.Application\CLSID") as key:
            clsid, _ = winreg.QueryValueEx(key, "")
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\LocalServer32") as key:
            raw, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return None
    raw = raw.strip()
    if raw.startswith('"'):
        m = re.match(r'^"([^"]+)"', raw)
        if m:
            return m.group(1)
    m = re.match(r"^(.+?\.exe)\b", raw, flags=re.IGNORECASE)
    return m.group(1) if m else raw


def get_illustrator_procs() -> list[dict]:
    """Return currently running Illustrator processes via PowerShell."""
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        "Get-Process Illustrator -ErrorAction SilentlyContinue | Select-Object Id,MainWindowTitle | ConvertTo-Json -Compress",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    out = res.stdout.strip()
    if not out:
        return []
    data = json.loads(out)
    return [data] if isinstance(data, dict) else data


def to_posix(p: Path) -> str:
    return str(p).replace("\\", "/")


def js_quote(s: str) -> str:
    return (
        '"'
        + s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        + '"'
    )


def build_wrapper_jsx(target_jsx: Path, sentinel_json: Path, allow_quit: bool) -> str:
    target_posix = js_quote(to_posix(target_jsx))
    sentinel_posix = js_quote(to_posix(sentinel_json))
    allow_quit_js = "true" if allow_quit else "false"
    return f"""// Auto-generated ES3 ExtendScript wrapper by run_illustrator_jsx.py
#target illustrator

(function () {{
    function escJson(s) {{
        var v = String(s === undefined || s === null ? "" : s);
        return '"' + v.replace(/\\\\/g, "\\\\\\\\").replace(/"/g, '\\\\"').replace(/\\r/g, "\\\\r").replace(/\\n/g, "\\\\n").replace(/\\t/g, "\\\\t") + '"';
    }}

    var t0 = new Date().getTime();
    var oldLvl = app.userInteractionLevel;
    var initialDocs = app.documents.length;
    var status = "OK";
    var errMsg = "";
    var retVal = "";

    app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
    try {{
        var res = $.evalFile(new File({target_posix}));
        if (res !== undefined && res !== null) {{
            retVal = String(res);
        }}
    }} catch (err) {{
        status = "ERROR";
        errMsg = (err && err.message ? err.message : String(err)) + (err && err.line ? " (line " + err.line + ")" : "");
    }} finally {{
        try {{
            app.userInteractionLevel = oldLvl;
        }} catch (eRestore) {{}}
    }}

    var elapsedMs = new Date().getTime() - t0;
    var finalDocs = app.documents.length;
    var allowQuit = {allow_quit_js};
    var shouldQuit = allowQuit && (finalDocs === 0);

    var sf = new File({sentinel_posix});
    sf.encoding = "UTF-8";
    sf.open("w");
    sf.write(
        "{{\\n" +
        '  "status": ' + escJson(status) + ",\\n" +
        '  "elapsed_ms": ' + elapsedMs + ",\\n" +
        '  "initial_docs": ' + initialDocs + ",\\n" +
        '  "final_docs": ' + finalDocs + ",\\n" +
        '  "ai_version": ' + escJson(app.version) + ",\\n" +
        '  "result": ' + escJson(retVal) + ",\\n" +
        '  "auto_quit": ' + (shouldQuit ? "true" : "false") + ",\\n" +
        '  "error": ' + escJson(errMsg) + "\\n" +
        "}}\\n"
    );
    sf.close();

    if (shouldQuit) {{
        try {{
            app.quit();
        }} catch (eq1) {{
            try {{
                app.executeMenuCommand("quit");
            }} catch (eq2) {{}}
        }}
    }}
    return status + "|" + retVal;
}})();
"""


def wait_for_sentinel(sentinel_json: Path, timeout_s: float) -> dict | None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if sentinel_json.exists():
            try:
                raw = sentinel_json.read_text(encoding="utf-8").strip()
                if raw:
                    return json.loads(raw)
            except (OSError, json.JSONDecodeError):
                pass
        time.sleep(0.3)
    return None


def wait_for_illustrator_exit(timeout_s: float = 10.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if not get_illustrator_procs():
            return True
        time.sleep(0.3)
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Run an Adobe Illustrator .jsx script hands-free via COM or CLI.")
    ap.add_argument("--jsx", required=True, help="Path to target .jsx script.")
    ap.add_argument("--timeout", type=float, default=120.0, help="Hard outer timeout in seconds (default: 120).")
    ap.add_argument(
        "--auto-quit",
        choices=["if-launched", "always-if-empty", "never"],
        default="if-launched",
        help="Safe auto-quit policy when 0 documents remain open (default: if-launched).",
    )
    ap.add_argument("--ai-exe", default=None, help="Optional explicit path to Illustrator.exe.")
    ap.add_argument(
        "--mode",
        choices=["auto", "com", "cli"],
        default="auto",
        help="Execution transport: auto resolves to verified COM automation; cli invokes Illustrator.exe directly.",
    )
    args = ap.parse_args()

    target_jsx = Path(args.jsx).resolve()
    if not target_jsx.exists():
        print(f"ERROR: Target .jsx not found: {target_jsx}", file=sys.stderr)
        return 1

    ai_exe = args.ai_exe or discover_illustrator_exe()
    transport = "com" if args.mode == "auto" else args.mode
    if transport == "cli" and (not ai_exe or not Path(ai_exe).exists()):
        print(f"ERROR: Illustrator.exe not found for cli mode: {ai_exe}", file=sys.stderr)
        return 1

    pre_procs = get_illustrator_procs()
    pre_running = len(pre_procs) > 0
    allow_quit = (args.auto_quit == "always-if-empty") or (args.auto_quit == "if-launched" and not pre_running)

    tmp_dir = Path(tempfile.gettempdir())
    tag = f"ai_jsx_runner_{os.getpid()}_{int(time.time() * 1000)}"
    wrapper_jsx = tmp_dir / f"{tag}.jsx"
    sentinel_json = tmp_dir / f"{tag}.json"
    wrapper_jsx.write_text(build_wrapper_jsx(target_jsx, sentinel_json, allow_quit), encoding="utf-8")

    proc: subprocess.Popen | None = None
    try:
        if transport == "com":
            jsx_ps_escaped = str(wrapper_jsx).replace("'", "''")
            ps_cmd = (
                "$ErrorActionPreference = 'Stop'; "
                "$app = New-Object -ComObject Illustrator.Application; "
                f"$r = $app.DoJavaScriptFile('{jsx_ps_escaped}'); "
                "Write-Output $r"
            )
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        else:
            proc = subprocess.Popen(
                [str(ai_exe), str(wrapper_jsx)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )

        data = wait_for_sentinel(sentinel_json, args.timeout)
        if data is None:
            if proc.poll() is None:
                proc.kill()
            print(
                f"ERROR: Timed out after {args.timeout:.1f}s waiting for Illustrator to finish {target_jsx.name}.\n"
                f"Possible cause: an open modal dialog or unsaved prompt inside desktop Illustrator.\n"
                f"Fallback: in Illustrator press Ctrl + F12 and select: {target_jsx}",
                file=sys.stderr,
            )
            return 2

        if proc.poll() is None:
            try:
                proc.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                proc.kill()

        process_exited = None
        if data.get("auto_quit"):
            process_exited = wait_for_illustrator_exit(10.0)

        output_payload = {
            "jsx": str(target_jsx),
            "transport": transport,
            "pre_running": pre_running,
            "ai_exe": ai_exe,
            **data,
            "process_exited": process_exited,
        }
        print(json.dumps(output_payload, ensure_ascii=False, indent=2))
        return 0 if data.get("status") == "OK" else 1
    finally:
        wrapper_jsx.unlink(missing_ok=True)
        sentinel_json.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
