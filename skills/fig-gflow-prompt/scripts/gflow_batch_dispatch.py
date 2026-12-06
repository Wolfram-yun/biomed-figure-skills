r"""Pure-Python Scheme 2 batch dispatcher for Google Flow via local Chrome CDP.

Connects directly over TCP + RFC 6455 WebSocket to Chrome's DevToolsActivePort
(zero external pip packages, zero screenshots, 0 Token during routine batches),
enforces a strict 0-retry 4-green-light circuit breaker, persists atomic checkpoints
for --resume, and prints structured handoff guidance for Scheme 1 MCP or the user.
"""

import argparse
import base64
import hashlib
import json
import os
import random
import re
import socket
import struct
import sys
import time
from urllib.parse import urlparse

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from build_gflow_js import build_fill_js, build_verify_js, load_selectors  # noqa: E402
from open_google_flow import (  # noqa: E402
    load_direct_prompt,
    resolve_default_registry,
    resolve_dispatch_plan,
    resolve_figure,
    resolve_prompt_file,
)

sys.stdout.reconfigure(encoding="utf-8")

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_HARD_MAX_SHOTS = 30
_STOP_USER_REASONS = frozenset({"auth_or_captcha", "page_alert", "connection_timeout"})


class CDPError(RuntimeError):
    """Structured error raised on CDP transport, handshake, or protocol failure."""

    def __init__(self, reason, message, details=None):
        super().__init__(message)
        self.reason = reason
        self.details = details or {}


def default_active_port_path():
    local_app = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(local_app, "Google", "Chrome", "User Data", "DevToolsActivePort")


def read_devtools_active_port(active_port_file=None):
    """Read Chrome's DevToolsActivePort file and return (host, port, ws_path, ws_url)."""
    path = os.path.abspath(active_port_file) if active_port_file else default_active_port_path()
    if not os.path.isfile(path):
        raise CDPError(
            "connection_timeout",
            f"DevToolsActivePort not found at {path}. Open chrome://inspect/#remote-debugging in desktop Chrome.",
            {"active_port_file": path},
        )
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    if len(lines) < 2:
        raise CDPError("connection_timeout", f"Invalid DevToolsActivePort content in {path}")
    try:
        port = int(lines[0])
    except ValueError as exc:
        raise CDPError("connection_timeout", f"Invalid port '{lines[0]}' in {path}") from exc
    ws_path = lines[1] if lines[1].startswith("/") else "/" + lines[1]
    ws_url = f"ws://127.0.0.1:{port}{ws_path}"
    return "127.0.0.1", port, ws_path, ws_url


class SimpleCDPClient:
    """Minimal RFC 6455 WebSocket + CDP JSON-RPC client using Python stdlib sockets."""

    def __init__(self, ws_url, connect_timeout=45.0):
        self.ws_url = ws_url
        self.connect_timeout = float(connect_timeout)
        self._sock = None
        self._buf = bytearray()
        self._next_id = 0
        self.events = []

    def connect(self):
        parsed = urlparse(self.ws_url)
        if parsed.scheme not in ("ws", ""):
            raise CDPError("connection_timeout", f"Unsupported WebSocket scheme: {parsed.scheme}")
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 9222
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query

        deadline = time.monotonic() + self.connect_timeout
        try:
            sock = socket.create_connection((host, port), timeout=min(10.0, self.connect_timeout))
        except OSError as exc:
            raise CDPError("connection_timeout", f"TCP connect failed to {host}:{port}: {exc}") from exc

        self._sock = sock
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            ).encode("ascii")
            sock.sendall(req)

            raw = bytearray()
            while b"\r\n\r\n" not in raw:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CDPError(
                        "connection_timeout",
                        "Timed out waiting for Chrome remote-debugging approval during WebSocket handshake.",
                    )
                sock.settimeout(remaining)
                try:
                    chunk = sock.recv(4096)
                except (socket.timeout, TimeoutError) as exc:
                    raise CDPError(
                        "connection_timeout",
                        "Timed out waiting for Chrome remote-debugging approval during WebSocket handshake.",
                    ) from exc
                except OSError as exc:
                    raise CDPError(
                        "connection_timeout",
                        f"Socket read failed during handshake: {exc}",
                    ) from exc
                if not chunk:
                    raise CDPError("connection_timeout", "Chrome closed socket during WebSocket handshake.")
                raw.extend(chunk)
                if len(raw) > 65536:
                    raise CDPError("connection_timeout", "HTTP handshake response exceeded 64 KB.")

            sep_idx = raw.index(b"\r\n\r\n") + 4
            header_bytes = bytes(raw[:sep_idx])
            self._buf = bytearray(raw[sep_idx:])

            header_text = header_bytes.decode("latin-1", errors="replace")
            status_line = header_text.splitlines()[0] if header_text else ""
            if "101" not in status_line:
                raise CDPError("connection_timeout", f"WebSocket upgrade rejected: {status_line}")

            expected_accept = base64.b64encode(
                hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            accept_ok = False
            for line in header_text.splitlines()[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    if k.strip().lower() == "sec-websocket-accept" and v.strip() == expected_accept:
                        accept_ok = True
                        break
            if not accept_ok:
                raise CDPError("connection_timeout", "Invalid Sec-WebSocket-Accept from CDP endpoint.")
        except Exception:
            self.close()
            raise

    def close(self):
        if self._sock is not None:
            try:
                self._send_frame(0x8, b"")
            except Exception:
                pass
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def _recv_exact(self, n, deadline):
        while len(self._buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CDPError("connection_timeout", "Timed out waiting for CDP response frame.")
            self._sock.settimeout(remaining)
            try:
                chunk = self._sock.recv(max(4096, n - len(self._buf)))
            except socket.timeout as exc:
                raise CDPError("connection_timeout", "Socket timed out waiting for CDP frame.") from exc
            except OSError as exc:
                raise CDPError("connection_timeout", f"Socket read failed: {exc}") from exc
            if not chunk:
                raise CDPError("connection_timeout", "CDP WebSocket closed unexpectedly.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode, payload):
        if self._sock is None:
            raise CDPError("connection_timeout", "WebSocket is not connected.")
        first_byte = 0x80 | (opcode & 0x0F)
        length = len(payload)
        mask_key = os.urandom(4)
        header = bytearray([first_byte])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def _recv_message(self, deadline):
        fragments = bytearray()
        msg_opcode = None
        while True:
            b1, b2 = self._recv_exact(2, deadline)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._recv_exact(2, deadline))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._recv_exact(8, deadline))
            mask_key = self._recv_exact(4, deadline) if masked else None
            payload = self._recv_exact(length, deadline) if length else b""
            if mask_key:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:
                raise CDPError("connection_timeout", "Chrome closed the CDP WebSocket connection.")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue

            if opcode != 0x0:
                msg_opcode = opcode
                fragments = bytearray(payload)
            else:
                fragments.extend(payload)

            if fin:
                if msg_opcode == 0x1:
                    return fragments.decode("utf-8", errors="replace")
                return bytes(fragments)

    def send_cmd(self, method, params=None, session_id=None, timeout=20.0):
        self._next_id += 1
        cmd_id = self._next_id
        packet = {"id": cmd_id, "method": method}
        if params:
            packet["params"] = params
        if session_id:
            packet["sessionId"] = session_id
        encoded = json.dumps(packet, ensure_ascii=False).encode("utf-8")
        self._send_frame(0x1, encoded)

        deadline = time.monotonic() + float(timeout)
        while True:
            raw_msg = self._recv_message(deadline)
            if not isinstance(raw_msg, str):
                continue
            msg = json.loads(raw_msg)
            if msg.get("id") == cmd_id:
                if "error" in msg and msg["error"]:
                    err = msg["error"]
                    raise CDPError(
                        "cdp_protocol_error",
                        f"{method} failed: {err.get('message', err)}",
                        {"method": method, "cdp_error": err},
                    )
                return msg.get("result") or {}
            if "method" in msg:
                self.events.append(msg)
                if len(self.events) > 200:
                    self.events = self.events[-100:]


def derive_expected_url_token(target_url, explicit_expected=""):
    if explicit_expected and explicit_expected.strip():
        return explicit_expected.strip()
    m_edit = re.search(r"/edit/([^/?#]+)", target_url)
    if m_edit:
        return f"/edit/{m_edit.group(1)}"
    m_col = re.search(r"/collection/([^/?#]+)", target_url)
    if m_col:
        return f"/collection/{m_col.group(1)}"
    return target_url


def resolve_manifest_jobs(manifest_path, cli_registry="", cli_max_shots=None):
    """Load manifest JSON and resolve registry-backed or direct registry-free jobs."""
    m_abs = os.path.abspath(manifest_path)
    m_dir = os.path.dirname(m_abs)
    with open(m_abs, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    raw_jobs = manifest.get("jobs")
    if not isinstance(raw_jobs, list) or not raw_jobs:
        raise ValueError(f"Manifest {m_abs} must contain a non-empty 'jobs' list.")

    needs_registry = any(isinstance(it, dict) and (it.get("figure") or "").strip() for it in raw_jobs)
    registry = None
    reg_path = ""
    if needs_registry:
        reg_path = os.path.abspath(cli_registry or manifest.get("registry") or resolve_default_registry())
        with open(reg_path, "r", encoding="utf-8") as f:
            registry = json.load(f)

    resolved_jobs = []
    for idx, item in enumerate(raw_jobs):
        if not isinstance(item, dict):
            raise ValueError(f"Manifest job #{idx + 1} must be an object.")
        fig_query = (item.get("figure") or "").strip()

        if fig_query:
            fig = resolve_figure(registry, fig_query)
            raw_pf = (item.get("prompt_file") or "").strip()
            if raw_pf and not os.path.isabs(raw_pf) and not os.path.isfile(raw_pf):
                cand_pf = os.path.join(m_dir, raw_pf)
                if os.path.isfile(cand_pf):
                    raw_pf = cand_pf
            prompt_path = "" if (item.get("prompt_text") or "").strip() else resolve_prompt_file(fig, raw_pf)
            if not prompt_path and not (item.get("prompt_text") or "").strip():
                raise FileNotFoundError(f"No prompt file resolved for job #{idx + 1} ({fig_query}).")

            plan = resolve_dispatch_plan(
                registry,
                fig,
                prompt_path=prompt_path,
                block_index=int(item.get("block", 0)),
                variant=(item.get("variant") or "auto"),
                target_mode=(item.get("target") or "auto"),
                image_query=(item.get("image") or ""),
                explicit_url=(item.get("url") or ""),
                explicit_edit_id=(item.get("edit_id") or ""),
            )
            if (item.get("prompt_text") or "").strip():
                selected = load_direct_prompt(prompt_text=item["prompt_text"])
            else:
                selected = plan.get("selected")
            if not selected or not (selected.get("content") or "").strip():
                raise ValueError(f"Job #{idx + 1} ({fig_query}) resolved an empty prompt block.")

            target_url = (plan.get("target_url") or "").strip()
            if not target_url.startswith("https://flow.google.com/project/"):
                raise ValueError(
                    f"Job #{idx + 1} resolved non-Flow project URL '{target_url}'. Refusing unsafe target."
                )

            job_id = (item.get("id") or "").strip() or f"job_{idx + 1:02d}_{plan['figure_id']}_{plan['block_kind']}"
            expected_url = derive_expected_url_token(target_url, item.get("expected_url") or "")
            resolved_jobs.append({
                "index": idx + 1,
                "id": job_id,
                "figure_id": plan["figure_id"],
                "prompt_file": plan["prompt_file"],
                "block_index": int(item.get("block", 0)),
                "block_title": selected["title"],
                "block_kind": selected["kind"],
                "route_kind": plan["route_kind"],
                "target_url": target_url,
                "expected_url": expected_url,
                "keep_agent": bool(item.get("keep_agent", False)),
                "prompt_text": selected["content"],
                "prompt_chars": len(selected["content"]),
                "matched_image": plan.get("matched_image") or "",
            })
        else:
            target_url = (item.get("url") or "").strip()
            if not target_url.startswith("https://flow.google.com/project/"):
                raise ValueError(
                    f"Direct job #{idx + 1} requires 'url' starting with 'https://flow.google.com/project/' (got '{target_url}')."
                )
            raw_pt = item.get("prompt_text") or ""
            raw_pf = (item.get("prompt_file") or "").strip()
            if raw_pf and not os.path.isabs(raw_pf) and not os.path.isfile(raw_pf):
                cand_pf = os.path.join(m_dir, raw_pf)
                if os.path.isfile(cand_pf):
                    raw_pf = cand_pf
            selected = load_direct_prompt(
                prompt_text=raw_pt,
                prompt_file=raw_pf,
                block_index=int(item.get("block", 0)),
                variant=(item.get("variant") or "auto"),
            )
            route_kind = "edit_page" if "/edit/" in target_url else "collection"
            figure_id = (item.get("label") or "").strip() or "direct"
            job_id = (item.get("id") or "").strip() or f"job_{idx + 1:02d}_{figure_id}_{selected['kind']}"
            expected_url = derive_expected_url_token(target_url, item.get("expected_url") or "")
            resolved_jobs.append({
                "index": idx + 1,
                "id": job_id,
                "figure_id": figure_id,
                "prompt_file": os.path.abspath(raw_pf) if raw_pf else "",
                "block_index": int(item.get("block", 0)),
                "block_title": selected["title"],
                "block_kind": selected["kind"],
                "route_kind": route_kind,
                "target_url": target_url,
                "expected_url": expected_url,
                "keep_agent": bool(item.get("keep_agent", False)),
                "prompt_text": selected["content"],
                "prompt_chars": len(selected["content"]),
                "matched_image": "",
            })

    cfg = {
        "manifest_path": m_abs,
        "registry_path": reg_path,
        "delay_min": float(manifest.get("delay_min", 6.0)),
        "delay_max": float(manifest.get("delay_max", 12.0)),
        "max_shots": int(cli_max_shots if cli_max_shots is not None else manifest.get("max_shots", 20)),
    }
    return cfg, resolved_jobs


def default_state_path(manifest_path):
    stem, _ = os.path.splitext(os.path.abspath(manifest_path))
    return stem + ".state.json"


def load_or_init_state(state_path, manifest_path, jobs, resume=False):
    if resume and os.path.isfile(state_path):
        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
        by_id = {j["id"]: j for j in state.get("jobs", [])}
        synced = []
        for job in jobs:
            prev = by_id.get(job["id"])
            if prev and prev.get("status") == "done":
                synced.append(prev)
            else:
                synced.append({
                    "id": job["id"],
                    "figure_id": job["figure_id"],
                    "route_kind": job["route_kind"],
                    "target_url": job["target_url"],
                    "prompt_chars": job["prompt_chars"],
                    "status": "pending",
                })
        state["jobs"] = synced
        return state

    return {
        "schema_version": "1.0",
        "manifest_path": manifest_path,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "jobs": [
            {
                "id": j["id"],
                "figure_id": j["figure_id"],
                "route_kind": j["route_kind"],
                "target_url": j["target_url"],
                "prompt_chars": j["prompt_chars"],
                "status": "pending",
            }
            for j in jobs
        ],
    }


def save_state_atomic(state_path, state):
    state["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    os.makedirs(os.path.dirname(os.path.abspath(state_path)), exist_ok=True)
    tmp_path = state_path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, state_path)


def classify_handoff_action(reason):
    if reason in _STOP_USER_REASONS:
        return "STOP_FOR_USER"
    return "FALLBACK_TO_SCHEME1_MCP"


def eval_js_fn(client, session_id, fn_source, timeout=20.0):
    expr = f"({fn_source})()"
    res = client.send_cmd(
        "Runtime.evaluate",
        {"expression": expr, "awaitPromise": True, "returnByValue": True},
        session_id=session_id,
        timeout=timeout,
    )
    if res.get("exceptionDetails"):
        exc = res["exceptionDetails"]
        msg = exc.get("text") or exc.get("exception", {}).get("description") or "JS exception"
        raise CDPError("js_exception", msg, {"exception": exc})
    return (res.get("result") or {}).get("value")


def open_cdp_session(args, prefer_url="https://flow.google.com/"):
    if args.ws_url:
        ws_url = args.ws_url
        ws_source = "explicit_ws_url"
    else:
        _, _, _, ws_url = read_devtools_active_port(args.active_port_file or None)
        ws_source = args.active_port_file or default_active_port_path()

    print(
        "正在连接桌面 Chrome 远程调试通道（若 Chrome 弹出「允许远程调试」，请点击一次「允许」）...",
        flush=True,
    )
    client = SimpleCDPClient(ws_url, connect_timeout=args.connect_timeout)
    client.connect()
    version = client.send_cmd("Browser.getVersion", timeout=args.connect_timeout)
    targets_res = client.send_cmd("Target.getTargets", timeout=15.0)
    targets = targets_res.get("targetInfos") or []
    pages = [t for t in targets if t.get("type") == "page"]
    chosen = None
    for t in pages:
        u = t.get("url") or ""
        if "flow.google.com/project/" in u:
            chosen = t
            break
    if not chosen:
        for t in pages:
            if "flow.google.com" in (t.get("url") or ""):
                chosen = t
                break
    return client, ws_source, version, pages, chosen


def dispatch_trusted_click(client, session_id, btn_center, no_jitter=False):
    bx = float(btn_center["x"])
    by = float(btn_center["y"])
    if not no_jitter:
        bx += random.uniform(-2.0, 2.0)
        by += random.uniform(-2.0, 2.0)
    x = round(bx, 1)
    y = round(by, 1)

    client.send_cmd(
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": x, "y": y, "button": "none"},
        session_id=session_id,
    )
    time.sleep(0.02 if no_jitter else random.uniform(0.08, 0.16))
    client.send_cmd(
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1},
        session_id=session_id,
    )
    time.sleep(0.02 if no_jitter else random.uniform(0.05, 0.12))
    client.send_cmd(
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1},
        session_id=session_id,
    )


def build_handoff_payload(
    ok,
    state_path,
    state,
    failed_job=None,
    reason="",
    message="",
    verify_snapshot=None,
):
    done_ids = [j["id"] for j in state.get("jobs", []) if j.get("status") == "done"]
    pending_ids = [j["id"] for j in state.get("jobs", []) if j.get("status") != "done"]
    payload = {
        "ok": ok,
        "done_count": len(done_ids),
        "remaining_count": len(pending_ids),
        "done_ids": done_ids,
        "remaining_ids": pending_ids,
        "state_file": state_path,
    }
    if not ok:
        action = classify_handoff_action(reason)
        payload.update({
            "failed_job": failed_job or {},
            "reason": reason,
            "handoff_action": action,
            "message": message,
            "verify_snapshot": verify_snapshot or {},
            "resume_hint": (
                "先按 handoff_action 处理卡住的一发，再加 --resume 从断点继续（已完成条目不会重复提交）。"
            ),
        })
    return payload


def run_probe_only(args, selectors_cfg):
    client = None
    try:
        client, ws_source, version, pages, chosen = open_cdp_session(args)
        verify_res = None
        if chosen:
            att = client.send_cmd(
                "Target.attachToTarget",
                {"targetId": chosen["targetId"], "flatten": True},
                timeout=15.0,
            )
            sid = att.get("sessionId")
            try:
                client.send_cmd("Runtime.enable", session_id=sid, timeout=10.0)
            except CDPError:
                pass
            verify_res = eval_js_fn(client, sid, build_verify_js(selectors_cfg), timeout=15.0)

        out = {
            "ok": True,
            "mode": "probe_only",
            "ws_source": ws_source,
            "browser_product": version.get("product", ""),
            "page_count": len(pages),
            "flow_tab_found": bool(chosen),
            "flow_tab_url": chosen.get("url", "") if chosen else "",
            "verify_snapshot": verify_res,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except CDPError as exc:
        out = {
            "ok": False,
            "mode": "probe_only",
            "reason": exc.reason,
            "handoff_action": classify_handoff_action(exc.reason),
            "message": str(exc),
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 2
    finally:
        if client is not None:
            client.close()


def run_batch(args, cfg, jobs, selectors_cfg):
    max_shots = int(cfg["max_shots"])
    if max_shots < 1 or max_shots > _HARD_MAX_SHOTS:
        raise ValueError(f"--max-shots must be between 1 and {_HARD_MAX_SHOTS} (got {max_shots}).")

    state_path = os.path.abspath(args.state) if args.state else default_state_path(cfg["manifest_path"])
    state = load_or_init_state(state_path, cfg["manifest_path"], jobs, resume=args.resume)
    state_by_id = {j["id"]: j for j in state["jobs"]}
    pending = [j for j in jobs if state_by_id[j["id"]].get("status") != "done"]

    if not pending:
        print(json.dumps(build_handoff_payload(True, state_path, state), ensure_ascii=False, indent=2))
        return 0

    if len(pending) > max_shots:
        raise ValueError(
            f"Pending shots ({len(pending)}) exceed safety cap --max-shots={max_shots}."
        )

    delay_min = max(0.0, float(args.delay_min if args.delay_min is not None else cfg["delay_min"]))
    delay_max = max(delay_min, float(args.delay_max if args.delay_max is not None else cfg["delay_max"]))
    verify_js = build_verify_js(selectors_cfg)

    client = None
    current_job = None
    try:
        client, _, _, _, chosen = open_cdp_session(args)
        if not chosen:
            created = client.send_cmd(
                "Target.createTarget",
                {"url": pending[0]["target_url"]},
                timeout=15.0,
            )
            target_id = created.get("targetId")
        else:
            target_id = chosen["targetId"]

        att = client.send_cmd(
            "Target.attachToTarget",
            {"targetId": target_id, "flatten": True},
            timeout=15.0,
        )
        sid = att["sessionId"]
        for domain in ("Page.enable", "Runtime.enable"):
            try:
                client.send_cmd(domain, session_id=sid, timeout=10.0)
            except CDPError:
                pass
        try:
            client.send_cmd("Target.activateTarget", {"targetId": target_id}, timeout=10.0)
        except CDPError:
            pass

        for p_idx, job in enumerate(pending):
            current_job = job
            rec = state_by_id[job["id"]]

            # Guard: local file upload requires Scheme 1 MCP upload_file
            if job["route_kind"] == "upload_in_collection":
                rec["status"] = "failed"
                rec["failure_reason"] = "needs_upload_fallback_to_mcp"
                rec["handoff_action"] = "FALLBACK_TO_SCHEME1_MCP"
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason="needs_upload_fallback_to_mcp",
                    message="This job requires uploading a local base image; hand off this shot to Scheme 1 MCP.",
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            # Pre-flight check on current tab state
            pre = eval_js_fn(client, sid, verify_js, timeout=15.0) or {}
            if pre.get("auth_or_captcha"):
                rec["status"] = "failed"
                rec["failure_reason"] = "auth_or_captcha"
                rec["handoff_action"] = "STOP_FOR_USER"
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason="auth_or_captcha",
                    message="Login wall or reCAPTCHA detected before dispatch. Stopping cleanly for user.",
                    verify_snapshot=pre,
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            if pre.get("alerts"):
                rec["status"] = "failed"
                rec["failure_reason"] = "page_alert"
                rec["handoff_action"] = "STOP_FOR_USER"
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason="page_alert",
                    message=f"Visible alert toast detected before dispatch: {pre.get('alerts')}",
                    verify_snapshot=pre,
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            cur_url = pre.get("url") or ""
            if job["expected_url"] not in cur_url:
                client.send_cmd("Page.navigate", {"url": job["target_url"]}, session_id=sid, timeout=20.0)
                nav_deadline = time.monotonic() + float(args.nav_timeout)
                nav_ok = False
                while time.monotonic() < nav_deadline:
                    nav_state = eval_js_fn(
                        client,
                        sid,
                        "async () => ({ url: location.href, ready: document.readyState })",
                        timeout=10.0,
                    ) or {}
                    cur_url = nav_state.get("url") or ""
                    if job["expected_url"] in cur_url and nav_state.get("ready") in ("interactive", "complete"):
                        nav_ok = True
                        break
                    time.sleep(0.3 if args.no_jitter else 0.5)
                if not nav_ok:
                    rec["status"] = "failed"
                    rec["failure_reason"] = "url_mismatch"
                    rec["handoff_action"] = "FALLBACK_TO_SCHEME1_MCP"
                    save_state_atomic(state_path, state)
                    payload = build_handoff_payload(
                        False,
                        state_path,
                        state,
                        failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                        reason="url_mismatch",
                        message=f"Page did not land on expected URL '{job['expected_url']}' (got '{cur_url}').",
                    )
                    print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                    return 2
                pre = eval_js_fn(client, sid, verify_js, timeout=15.0) or {}
                if pre.get("auth_or_captcha"):
                    rec["status"] = "failed"
                    rec["failure_reason"] = "auth_or_captcha"
                    rec["handoff_action"] = "STOP_FOR_USER"
                    save_state_atomic(state_path, state)
                    payload = build_handoff_payload(
                        False,
                        state_path,
                        state,
                        failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                        reason="auth_or_captcha",
                        message="Login wall or reCAPTCHA detected after navigation.",
                        verify_snapshot=pre,
                    )
                    print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                    return 2
                if pre.get("alerts"):
                    rec["status"] = "failed"
                    rec["failure_reason"] = "page_alert"
                    rec["handoff_action"] = "STOP_FOR_USER"
                    save_state_atomic(state_path, state)
                    payload = build_handoff_payload(
                        False,
                        state_path,
                        state,
                        failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                        reason="page_alert",
                        message=f"Visible alert toast detected after navigation: {pre.get('alerts')}",
                        verify_snapshot=pre,
                    )
                    print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                    return 2

            before_tiles = int(pre.get("completed_image_count") or 0)

            # Atomic fill (legacy_js_click=False so we only click via trusted CDP Input.dispatchMouseEvent)
            fill_js = build_fill_js(
                job["prompt_text"],
                selectors_cfg,
                disable_agent=(not job["keep_agent"]),
                legacy_js_click=False,
                expected_url=job["expected_url"],
            )
            fill_res = eval_js_fn(client, sid, fill_js, timeout=25.0) or {}
            if not isinstance(fill_res, dict) or not fill_res.get("ok"):
                reason = (fill_res.get("reason") if isinstance(fill_res, dict) else "") or "selector_miss"
                rec["status"] = "failed"
                rec["failure_reason"] = reason
                rec["handoff_action"] = classify_handoff_action(reason)
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason=reason,
                    message=f"Fill failed with reason '{reason}' (0 click retries).",
                    verify_snapshot=fill_res if isinstance(fill_res, dict) else {},
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            btn_center = fill_res.get("btn_center") or {}
            if not btn_center or btn_center.get("x") is None or btn_center.get("y") is None:
                rec["status"] = "failed"
                rec["failure_reason"] = "selector_miss"
                rec["handoff_action"] = "FALLBACK_TO_SCHEME1_MCP"
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason="selector_miss",
                    message="Missing btn_center coordinates after fill.",
                    verify_snapshot=fill_res,
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            # Single trusted CDP mouse click (0 retries!)
            dispatch_trusted_click(client, sid, btn_center, no_jitter=args.no_jitter)

            # 4-Green-Light Verification Polling (read-only only; NEVER click twice)
            v_deadline = time.monotonic() + float(args.verify_timeout)
            last_v = {}
            all_green = False
            while True:
                last_v = eval_js_fn(client, sid, verify_js, timeout=15.0) or {}
                if last_v.get("auth_or_captcha"):
                    rec["status"] = "failed"
                    rec["failure_reason"] = "auth_or_captcha"
                    rec["handoff_action"] = "STOP_FOR_USER"
                    save_state_atomic(state_path, state)
                    payload = build_handoff_payload(
                        False,
                        state_path,
                        state,
                        failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                        reason="auth_or_captcha",
                        message="Login wall or reCAPTCHA appeared after click.",
                        verify_snapshot=last_v,
                    )
                    print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                    return 2

                if last_v.get("alerts"):
                    rec["status"] = "failed"
                    rec["failure_reason"] = "page_alert"
                    rec["handoff_action"] = "STOP_FOR_USER"
                    save_state_atomic(state_path, state)
                    payload = build_handoff_payload(
                        False,
                        state_path,
                        state,
                        failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                        reason="page_alert",
                        message=f"Visible alert toast appeared after click: {last_v.get('alerts')}",
                        verify_snapshot=last_v,
                    )
                    print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                    return 2

                g1_url = job["expected_url"] in (last_v.get("url") or "")
                g2_clean = (not last_v.get("auth_or_captcha")) and (not last_v.get("alerts"))
                g3_cleared = last_v.get("input_len") == 0
                g4_started = (
                    len(last_v.get("active_progress") or []) > 0
                    or int(last_v.get("completed_image_count") or 0) > before_tiles
                )
                if g1_url and g2_clean and g3_cleared and g4_started:
                    all_green = True
                    break
                if time.monotonic() >= v_deadline:
                    break
                time.sleep(float(args.verify_interval))

            if not all_green:
                reason = "url_mismatch" if job["expected_url"] not in (last_v.get("url") or "") else "verify_timeout"
                rec["status"] = "failed"
                rec["failure_reason"] = reason
                rec["handoff_action"] = classify_handoff_action(reason)
                rec["verify_snapshot"] = last_v
                save_state_atomic(state_path, state)
                payload = build_handoff_payload(
                    False,
                    state_path,
                    state,
                    failed_job={"id": job["id"], "figure_id": job["figure_id"], "target_url": job["target_url"]},
                    reason=reason,
                    message="4-green-light post-click verification did not pass within timeout (0 click retries).",
                    verify_snapshot=last_v,
                )
                print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
                return 2

            rec["status"] = "done"
            rec["completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            rec["verify_snapshot"] = last_v
            rec.pop("failure_reason", None)
            rec.pop("handoff_action", None)
            save_state_atomic(state_path, state)
            print(
                f"[OK {p_idx + 1}/{len(pending)}] {job['id']} -> "
                f"progress={last_v.get('active_progress')}, tiles={last_v.get('completed_image_count')}",
                flush=True,
            )

            if p_idx + 1 < len(pending) and delay_max > 0:
                pause = delay_min if args.no_jitter else random.uniform(delay_min, delay_max)
                if pause > 0:
                    time.sleep(pause)

        summary = build_handoff_payload(True, state_path, state)
        print("BATCH_COMPLETE:\n" + json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except CDPError as exc:
        if current_job is not None:
            rec = state_by_id.get(current_job["id"])
            if rec is not None:
                rec["status"] = "failed"
                rec["failure_reason"] = exc.reason
                rec["handoff_action"] = classify_handoff_action(exc.reason)
                save_state_atomic(state_path, state)
            failed_info = {
                "id": current_job["id"],
                "figure_id": current_job["figure_id"],
                "target_url": current_job["target_url"],
            }
        else:
            failed_info = {}
        payload = build_handoff_payload(
            False,
            state_path,
            state,
            failed_job=failed_info,
            reason=exc.reason,
            message=str(exc),
            verify_snapshot=exc.details,
        )
        print("HANDOFF_SUMMARY:\n" + json.dumps(payload, ensure_ascii=False, indent=2))
        return 2
    finally:
        if client is not None:
            client.close()


def main():
    parser = argparse.ArgumentParser(
        description="Scheme 2 local CDP batch dispatcher for Google Flow with 4-green-light circuit breaker."
    )
    parser.add_argument("--manifest", default="", help="Path to batch manifest JSON (required unless --probe-only)")
    parser.add_argument("--state", default="", help="Optional checkpoint JSON path (default: <manifest>.state.json)")
    parser.add_argument("--resume", action="store_true", help="Skip jobs marked 'done' in state JSON")
    parser.add_argument("--dry-run", action="store_true", help="Resolve manifest jobs and print routing without touching Chrome")
    parser.add_argument("--probe-only", action="store_true", help="Read-only CDP handshake & active Google Flow status check")
    parser.add_argument("--registry", default="", help="Optional override for prompt_registry.json")
    parser.add_argument("--selectors", default=os.path.join(SCRIPT_DIR, "google_flow_selectors.json"), help="Path to selectors JSON")
    parser.add_argument("--ws-url", default="", help="Optional explicit ws://127.0.0.1:PORT/devtools/browser/... override")
    parser.add_argument("--active-port-file", default="", help="Optional override for Chrome DevToolsActivePort path")
    parser.add_argument("--delay-min", type=float, default=None, help="Min randomized sleep seconds between shots (default 6.0)")
    parser.add_argument("--delay-max", type=float, default=None, help="Max randomized sleep seconds between shots (default 12.0)")
    parser.add_argument("--max-shots", type=int, default=None, help=f"Safety cap on shots per batch (default 20, hard max {_HARD_MAX_SHOTS})")
    parser.add_argument("--connect-timeout", type=float, default=45.0, help="Seconds to wait for Chrome CDP connection/approval")
    parser.add_argument("--nav-timeout", type=float, default=12.0, help="Seconds to wait for Page.navigate to reach expected URL")
    parser.add_argument("--verify-timeout", type=float, default=12.0, help="Seconds to poll 4-green-light verification after click")
    parser.add_argument("--verify-interval", type=float, default=1.0, help="Seconds between read-only verification polls")
    parser.add_argument("--no-jitter", action="store_true", help="Disable click/timing jitter for deterministic testing")
    args = parser.parse_args()

    selectors_cfg = load_selectors(os.path.abspath(args.selectors))

    if args.probe_only:
        sys.exit(run_probe_only(args, selectors_cfg))

    if not args.manifest:
        parser.error("--manifest is required unless --probe-only is set.")

    cfg, jobs = resolve_manifest_jobs(args.manifest, cli_registry=args.registry, cli_max_shots=args.max_shots)

    if args.dry_run:
        summary = {
            "ok": True,
            "mode": "dry_run",
            "manifest_path": cfg["manifest_path"],
            "registry_path": cfg["registry_path"],
            "job_count": len(jobs),
            "delay_range_sec": [cfg["delay_min"], cfg["delay_max"]],
            "max_shots": cfg["max_shots"],
            "jobs": [
                {
                    "index": j["index"],
                    "id": j["id"],
                    "figure_id": j["figure_id"],
                    "route_kind": j["route_kind"],
                    "block_title": j["block_title"],
                    "target_url": j["target_url"],
                    "expected_url": j["expected_url"],
                    "prompt_chars": j["prompt_chars"],
                }
                for j in jobs
            ],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        sys.exit(0)

    sys.exit(run_batch(args, cfg, jobs, selectors_cfg))


if __name__ == "__main__":
    main()
