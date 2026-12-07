# -*- coding: utf-8 -*-
"""
Lõi xử lý Google AI Ultra & Pro Trial Manager
--------------------------------------------------
1. Tìm ADB, phát hiện giả lập (MuMu/LDPlayer/BlueStacks/SDK), kiểm tra môi trường.
2. Quét danh sách Pro Trial miễn phí và gói Ultra (30 TB / 20 TB) qua Billing 9.1.0.
3. Lọc gói 15/18 tháng gây lỗi Play, sắp xếp thứ tự và đặt Ultra ở cuối đơn.
4. Tạo payload launch cho Play Checkout (chỉ mở màn hình thanh toán, người dùng tự xác nhận).
"""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

from session_lock import SessionLease

MODE_ULTRA_30TB = "ultra_30tb"
MODE_ULTRA_20TB = "ultra_20tb"
MODE_PRO_ONLY = "pro_only"

ULTRA_SKUS = {
    MODE_ULTRA_30TB: ("g1.ai.pro", "Google AI Ultra (30 TB)"),
    MODE_ULTRA_20TB: ("g1.20tb.v2", "Google AI Ultra (20 TB)"),
}
ULTRA_SKU_IDS = {"g1.ai.pro", "g1.20tb.v2"}
ULTRA_LABELS = {sku: label for sku, label in ULTRA_SKUS.values()}

EXCLUDED_MONTHS = {15.0, 18.0}
INVALID_MONTH_SKUS = (
    "g1.ai.pro",
)

TRIAL_SKUS = [
    "g1.play.helium",
    "g1.2tb.ai.18months_eft",
    "g1.2tb.ai.15months_eft",
    "g1.2tb.ai.12months_eft",
    "g1.2tb.ai.9months_eft",
    "g1.2tb.ai.6months_eft",
    "g1.2tb.ai.4months_eft",
    "g1.2tb.ai.3months_eft",
    "g1.2tb.ai.2months_eft",
    "g1.2tb.ai.1month_eft",
    "g1.2tb.ai.subs_variant",
    "g1.5tb.ai.12months_eft",
    "g1.5tb.ai.6months_eft",
    "g1.30tb.ai.12months_eft",
    "g1.play.2tb.ai",
    "g1.play.2tb.ai.student",
    "g1.play.ai",
    "g1.ai.2tb.12months_eft",
    "g1.ai.5tb.12months_eft",
    "g1.gemini.2tb.12months_eft",
]

HERE = Path(__file__).resolve().parent
LIB_DIR = HERE / "_plan_a_lib"
MODULE_APK = LIB_DIR / "modules" / "module_910.apk"
REQUIRED_FRIDA = "16.5.9"
EMU_PORTS = ("16384", "16416", "16448", "7555", "62001", "21503", "5555")
REQUIRED_PACKAGES = (
    ("Play Store", "com.android.vending"),
    ("Google One", "com.google.android.apps.subscriptions.red"),
    ("Google Play Services", "com.google.android.gms"),
)

_PERIOD_RE = re.compile(r"P(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?")


def configure_console():
    """Đảm bảo xuất UTF-8 trên terminal Windows."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _run(cmd, timeout=30):
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", "not found"
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as exc:
        return 1, "", str(exc)


def _adb_candidates():
    which_adb = shutil.which("adb")
    return [
        str(HERE / "platform-tools" / "adb.exe"),
        os.environ.get("ADB_PATH", ""),
        r"C:\Program Files\Netease\MuMuPlayer\nx_device\12.0\shell\adb.exe",
        r"D:\Program Files\Netease\MuMuPlayer\nx_device\12.0\shell\adb.exe",
        r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe",
        r"C:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
        r"D:\Program Files\Netease\MuMu\nx_device\12.0\shell\adb.exe",
        r"C:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
        r"D:\Program Files\Netease\MuMuPlayer-12.0\shell\adb.exe",
        r"C:\Program Files\Netease\MuMuPlayerGlobal-12.0\shell\adb.exe",
        r"C:\Program Files\LDPlayer\LDPlayer9\adb.exe",
        r"D:\Program Files\LDPlayer\LDPlayer9\adb.exe",
        r"C:\Program Files\BlueStacks_nxt\HD-Adb.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
        os.path.expandvars(r"%USERPROFILE%\AppData\Local\Android\Sdk\platform-tools\adb.exe"),
        r"C:\platform-tools\adb.exe",
        r"D:\platform-tools\adb.exe",
        which_adb or "",
        "adb.exe",
        "adb",
    ]


def adb_path():
    """Tìm adb.exe khả dụng theo thứ tự ưu tiên nội bộ -> hệ thống."""
    seen = set()
    for candidate in _adb_candidates():
        if not candidate:
            continue
        norm = candidate.strip()
        if norm in seen:
            continue
        seen.add(norm)
        if norm not in ("adb", "adb.exe") and not Path(norm).is_file():
            continue
        code, _, _ = _run([norm, "version"], timeout=8)
        if code == 0:
            return norm
    return "adb"


def has_working_adb(adb=None):
    exe = adb or adb_path()
    code, _, _ = _run([exe, "version"], timeout=8)
    return code == 0


def parse_mumu_endpoints(info):
    endpoints = []
    if not isinstance(info, dict):
        return endpoints
    for row in info.values():
        if not isinstance(row, dict) or not row.get("is_android_started"):
            continue
        port = row.get("adb_port")
        if isinstance(port, int) and 0 < port < 65536:
            endpoints.append("%s:%d" % (row.get("adb_host_ip") or "127.0.0.1", port))
    return endpoints


def mumu_endpoints(adb):
    """Đọc cổng ADB thực tế của các instance MuMu đang chạy (kể cả clone)."""
    try:
        parents = Path(adb).resolve().parents
    except OSError:
        return []
    for parent in parents:
        manager = parent / "nx_main" / "MuMuManager.exe"
        if not manager.is_file():
            continue
        code, out, _ = _run([str(manager), "info", "-v", "all"], timeout=8)
        if code != 0:
            return []
        try:
            return parse_mumu_endpoints(json.loads(out))
        except ValueError:
            return []
    return []


def _serial_priority(serial):
    preferred = {
        "127.0.0.1:16384": 0,
        "127.0.0.1:16416": 1,
        "127.0.0.1:16448": 2,
        "127.0.0.1:7555": 3,
    }
    if serial in preferred:
        return preferred[serial]
    if serial.startswith("127.0.0.1:"):
        return 100
    if serial.startswith("emulator-"):
        return 200
    return 150


def _dedupe_devices(devices, fingerprints):
    """Gộp các bí danh transport trỏ cùng một máy ảo theo android_id."""
    selected = {}
    result = []
    for serial in devices:
        fingerprint = (fingerprints.get(serial) or "").strip()
        if not fingerprint or fingerprint.lower() == "null":
            result.append(serial)
            continue
        previous = selected.get(fingerprint)
        if previous is None:
            selected[fingerprint] = serial
            result.append(serial)
            continue
        if _serial_priority(serial) < _serial_priority(previous):
            result[result.index(previous)] = serial
            selected[fingerprint] = serial
    return result


def _device_fingerprint(adb, serial):
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "settings", "get", "secure", "android_id"], timeout=8)
    if code != 0:
        return ""
    return out.strip()


def device_responds(adb, serial):
    try:
        result = subprocess.run(
            [adb, "-s", serial, "shell", "-n", "id"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        print("[WARN] Bỏ qua %s: ADB shell quá thời gian phản hồi." % serial)
        return False
    except OSError as exc:
        print("[WARN] Không thể kiểm tra %s: %s" % (serial, exc))
        return False
    if result.returncode != 0 or not re.search(rb"\buid=\d+", result.stdout):
        err = result.stderr.decode("utf-8", "replace").strip() or "không có phản hồi shell hợp lệ"
        print("[WARN] Bỏ qua %s: %s" % (serial, err))
        return False
    return True


def _parse_google_accounts(text):
    """Trích xuất danh sách email Google (loại trùng, giữ thứ tự)."""
    if not text:
        return []
    found = re.findall(r"Account \{name=([^,}]+),\s*type=com\.google\}", text)
    if not found:
        found = re.findall(r"name=([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+)", text)
    result = []
    seen = set()
    for name in found:
        email = name.strip()
        if email and email not in seen:
            seen.add(email)
            result.append(email)
    return result


def device_accounts(adb, serial):
    """Đọc toàn bộ tài khoản Google (com.google) đang đăng nhập trên thiết bị."""
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "dumpsys", "account"], timeout=15)
    if code == 0 and out:
        accounts = _parse_google_accounts(out)
        if accounts:
            return accounts
    code, out, _ = _run(
        [adb, "-s", serial, "shell", "-n", "content", "query", "--uri", "content://com.google.android.gms.accounts/accounts"],
        timeout=15,
    )
    if code == 0 and out:
        return _parse_google_accounts(out)
    return []


def device_account(adb, serial):
    """Đọc email tài khoản Google đầu tiên đang đăng nhập trên thiết bị."""
    accounts = device_accounts(adb, serial)
    return accounts[0] if accounts else ""


def _device_booted(adb, serial):
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "getprop", "sys.boot_completed"], timeout=10)
    return code == 0 and out.strip() == "1"


def list_devices(dedupe=True):
    """Trả về danh sách serial thiết bị đang online và phản hồi shell."""
    adb = adb_path()
    if not has_working_adb(adb):
        return []
    _run([adb, "start-server"], timeout=20)
    endpoints = mumu_endpoints(adb) or ["127.0.0.1:" + port for port in EMU_PORTS]
    for endpoint in endpoints:
        _run([adb, "connect", endpoint], timeout=5)
    code, out, _ = _run([adb, "devices"], timeout=15)
    if code != 0:
        return []
    devices = []
    for line in out.splitlines()[1:]:
        line = line.strip()
        if not line or "\t" not in line:
            continue
        serial, state = line.split("\t", 1)
        serial = serial.strip()
        if state.strip() == "device" and device_responds(adb, serial):
            devices.append(serial)
    if not dedupe:
        return devices
    fingerprints = {serial: _device_fingerprint(adb, serial) for serial in devices}
    return _dedupe_devices(devices, fingerprints)


def list_device_infos(dedupe=True):
    """Trả về thông tin thiết bị kèm email Google để hiển thị trên UI."""
    adb = adb_path()
    serials = list_devices(dedupe=dedupe)
    infos = []
    for serial in serials:
        accounts = device_accounts(adb, serial)
        account = accounts[0] if accounts else ""
        booted = _device_booted(adb, serial)
        if len(accounts) > 1:
            label = "%s — %s (+%d)" % (serial, account, len(accounts) - 1)
        elif account:
            label = "%s — %s" % (serial, account)
        else:
            label = "%s — (chưa thấy tài khoản Google)" % serial
        if not booted:
            label += " [đang khởi động]"
        infos.append({
            "serial": serial,
            "account": account,
            "accounts": accounts,
            "booted": booted,
            "label": label,
        })
    return infos


def _frida_version():
    code, out, _ = _run([sys.executable, "-c", "import frida; print(frida.__version__)"], timeout=20)
    return out.strip() if code == 0 else ""


def _check_root(adb, serial):
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "id"], timeout=10)
    if code == 0 and re.search(r"\buid=0(?:\D|$)", out):
        return True, "đã root (uid=0)"
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "su -c id"], timeout=10)
    if code == 0 and re.search(r"\buid=0(?:\D|$)", out):
        return True, "hỗ trợ root qua su"
    _run([adb, "-s", serial, "root"], timeout=15)
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "id"], timeout=10)
    if code == 0 and re.search(r"\buid=0(?:\D|$)", out):
        return True, "đã bật adb root (uid=0)"
    return False, "chưa có quyền root (hãy bật Root trong cài đặt giả lập và khởi động lại)"


def _check_packages(adb, serial):
    code, out, _ = _run([adb, "-s", serial, "shell", "-n", "pm", "list", "packages"], timeout=25)
    if code != 0:
        return False, "không thể truy vấn danh sách gói ứng dụng"
    missing = [label for label, pkg in REQUIRED_PACKAGES if pkg not in out]
    if missing:
        return False, "thiếu: " + ", ".join(missing)
    return True, "đủ Play Store, Google One, Play Services"


def run_env_check(serial=None):
    """Kiểm tra toàn bộ môi trường mà không làm thoát tiến trình."""
    checks = []

    py_ver = "%d.%d.%d" % sys.version_info[:3]
    py_ok = sys.version_info >= (3, 9)
    checks.append({
        "name": "Python",
        "ok": py_ok,
        "detail": "%s (%s)" % (py_ver, "đạt >= 3.9" if py_ok else "cần Python 3.9+"),
    })

    frida_ver = _frida_version()
    frida_ok = bool(frida_ver)
    if frida_ok and not frida_ver.startswith(REQUIRED_FRIDA):
        frida_detail = "%s (khuyến nghị %s)" % (frida_ver, REQUIRED_FRIDA)
    elif frida_ok:
        frida_detail = frida_ver
    else:
        frida_detail = "chưa cài frida==%s" % REQUIRED_FRIDA
    checks.append({"name": "Frida", "ok": frida_ok, "detail": frida_detail})

    adb = adb_path()
    adb_ok = has_working_adb(adb)
    checks.append({
        "name": "ADB",
        "ok": adb_ok,
        "detail": adb if adb_ok else "không tìm thấy adb.exe hoạt động",
    })

    mod_ok = MODULE_APK.is_file()
    checks.append({
        "name": "Billing module 9.1.0",
        "ok": mod_ok,
        "detail": ("%.0f KB" % (MODULE_APK.stat().st_size / 1024)) if mod_ok else "thiếu _plan_a_lib/modules/module_910.apk",
    })

    picked_serial = serial or ""
    picked_account = ""
    if adb_ok:
        if picked_serial:
            if not device_responds(adb, picked_serial):
                _run([adb, "connect", picked_serial], timeout=8)
            online = device_responds(adb, picked_serial)
            if not online:
                picked_serial = ""
        if not picked_serial:
            infos = list_device_infos()
            for info in infos:
                if info["booted"] and info["account"]:
                    picked_serial = info["serial"]
                    picked_account = info["account"]
                    break
            if not picked_serial and infos:
                picked_serial = infos[0]["serial"]
                picked_account = infos[0]["account"]
        elif not picked_account:
            picked_account = device_account(adb, picked_serial)

    dev_ok = bool(picked_serial and picked_account and _device_booted(adb, picked_serial))
    if not adb_ok:
        dev_detail = "bỏ qua do thiếu ADB"
    elif not picked_serial:
        dev_detail = "không có thiết bị ADB trực tuyến"
    elif not _device_booted(adb, picked_serial):
        dev_detail = "%s chưa khởi động xong" % picked_serial
    elif not picked_account:
        dev_detail = "%s chưa đăng nhập tài khoản Google" % picked_serial
    else:
        dev_detail = "%s (%s)" % (picked_serial, picked_account)
    checks.append({"name": "Thiết bị & Google Account", "ok": dev_ok, "detail": dev_detail})

    if adb_ok and picked_serial:
        root_ok, root_detail = _check_root(adb, picked_serial)
        pkg_ok, pkg_detail = _check_packages(adb, picked_serial)
    else:
        root_ok, root_detail = False, "bỏ qua do chưa kết nối thiết bị"
        pkg_ok, pkg_detail = False, "bỏ qua do chưa kết nối thiết bị"
    checks.append({"name": "Quyền Root", "ok": root_ok, "detail": root_detail})
    checks.append({"name": "Ứng dụng cần thiết", "ok": pkg_ok, "detail": pkg_detail})

    print("== Kiểm tra môi trường ==")
    for item in checks:
        tag = "[OK]" if item["ok"] else "[X] "
        print("  %s %-26s %s" % (tag, item["name"] + ":", item["detail"]))

    overall = all(item["ok"] for item in checks)
    return {
        "ok": overall,
        "serial": picked_serial,
        "account": picked_account,
        "checks": checks,
    }


def period_to_months(period):
    if not period:
        return 0.0
    m = _PERIOD_RE.fullmatch(str(period).strip())
    if not m:
        return 0.0
    years = int(m.group(1) or 0)
    months = int(m.group(2) or 0)
    weeks = int(m.group(3) or 0)
    days = int(m.group(4) or 0)
    return years * 12 + months + weeks * 7 / 30.0 + days / 30.0


def months_label(months):
    if months <= 0:
        return "?"
    if abs(months - round(months)) < 0.01:
        n = int(round(months))
        if n % 12 == 0 and n >= 12:
            return "%d tháng (%d năm)" % (n, n // 12)
        return "%d tháng" % n
    return "%.1f tháng" % months


def load_bridge(serial):
    for p in (str(LIB_DIR), str(HERE)):
        if os.path.isdir(p) and p not in sys.path:
            sys.path.insert(0, p)
    try:
        import multiline_ultra as bridge_mod
    except Exception as exc:
        raise RuntimeError("Không thể nạp thư viện billing bridge: %s" % exc) from exc
    try:
        import plan_a_device as device_mod
    except Exception as exc:
        raise RuntimeError("Không thể nạp module điều khiển thiết bị: %s" % exc) from exc

    device_mod.ADB = adb_path()
    device_mod.SERIAL = serial
    device_mod.pick_device = lambda: None
    return bridge_mod


def parse_extra_skus(raw_text):
    if not raw_text:
        return []
    if isinstance(raw_text, (list, tuple, set)):
        items = raw_text
    else:
        items = re.split(r"[\s,;]+", str(raw_text))
    result = []
    seen = set()
    for item in items:
        sku = str(item).strip()
        if sku and sku not in seen:
            seen.add(sku)
            result.append(sku)
    return result


def candidate_skus_for_mode(mode=MODE_ULTRA_30TB, exclude_invalid_months=True, extra_skus=None):
    candidates = list(TRIAL_SKUS)
    if not exclude_invalid_months:
        for sku in INVALID_MONTH_SKUS:
            if sku not in candidates:
                candidates.append(sku)
    if mode in ULTRA_SKUS:
        ultra_sku = ULTRA_SKUS[mode][0]
        if ultra_sku not in candidates:
            candidates.append(ultra_sku)
    for sku in parse_extra_skus(extra_skus):
        if sku not in candidates:
            candidates.append(sku)
    return candidates


def scan_offers(bridge, mode=MODE_ULTRA_30TB, exclude_invalid_months=True, extra_skus=None):
    """Truy vấn SKU và phân loại Pro Trial ($0) cùng gói Ultra."""
    candidates = candidate_skus_for_mode(
        mode=mode,
        exclude_invalid_months=exclude_invalid_months,
        extra_skus=extra_skus,
    )
    print("[1/3] Đang truy vấn %d SKU ứng viên (chế độ: %s)..." % (len(candidates), mode))
    offers = bridge.query(candidates)
    print("      Nhận được %d offer từ Google Play" % len(offers))

    trials, ultras, skipped = [], [], []
    seen_trials = set()
    seen_ultras = set()
    target_ultra = ULTRA_SKUS[mode][0] if mode in ULTRA_SKUS else None

    for row in offers:
        prod = row.get("product")
        token = row.get("token")
        if not prod or not token:
            continue
        phases = row.get("phases")
        if not isinstance(phases, list) or not phases:
            continue
        head = phases[0]
        try:
            micros = int(head.get("micros"))
        except (TypeError, ValueError):
            continue
        period = head.get("period") or ""
        months = period_to_months(period)
        offer_id = row.get("id") or "(base)"
        formatted = head.get("formatted") or ("US$0.00" if micros == 0 else "?")

        if prod in ULTRA_SKU_IDS:
            if target_ultra is not None and prod != target_ultra and prod not in parse_extra_skus(extra_skus):
                continue
            key = (prod, offer_id)
            if key in seen_ultras:
                continue
            seen_ultras.add(key)
            ultras.append({
                "kind": "ultra",
                "product": prod,
                "offerId": offer_id,
                "token": token,
                "period": period,
                "months": months,
                "micros": micros,
                "formatted": formatted,
                "title": ULTRA_LABELS.get(prod, row.get("title") or prod),
            })
            continue

        if micros != 0 or months <= 0 or prod in seen_trials:
            continue
        seen_trials.add(prod)
        rec = {
            "kind": "trial",
            "product": prod,
            "offerId": offer_id,
            "token": token,
            "period": period,
            "months": months,
            "micros": micros,
            "formatted": formatted,
            "title": row.get("title") or prod,
        }
        if exclude_invalid_months and any(abs(months - ex) < 0.01 for ex in EXCLUDED_MONTHS):
            skipped.append(rec)
            continue
        trials.append(rec)

    trials.sort(key=lambda item: item["months"])
    combined = trials + ultras
    return {
        "offers": combined,
        "trials": trials,
        "ultras": ultras,
        "skipped": skipped,
    }


def order_for_checkout(selected, ensure_ultra_last=True):
    """Giữ thứ tự người dùng; tùy chọn đẩy toàn bộ Ultra xuống cuối đơn."""
    items = list(selected)
    if not ensure_ultra_last:
        return items
    trials = [item for item in items if item.get("kind") != "ultra"]
    ultras = [item for item in items if item.get("kind") == "ultra"]
    return trials + ultras


def build_launch_message(selected, ensure_ultra_last=True):
    ordered = order_for_checkout(selected, ensure_ultra_last=ensure_ultra_last)
    has_ultra = any(item.get("kind") == "ultra" for item in ordered)
    return {
        "action": "launch",
        "stage": "ultra-stack" if has_ultra else "trial-stack",
        "oldToken": "",
        "items": [
            {"product": item["product"], "offerToken": item["token"], "keep": False}
            for item in ordered
        ],
        "expectedProducts": [item["product"] for item in ordered],
    }


def print_scan_result(result):
    trials = result["trials"]
    ultras = result["ultras"]
    skipped = result["skipped"]
    if skipped:
        print("\n      Đã loại %d gói 15/18 tháng (Play sẽ từ chối khi mở):" % len(skipped))
        for s in skipped:
            print("        - %-30s %s" % (s["product"], months_label(s["months"])))

    items = trials + ultras
    if not items:
        print("\n      [!] Không tìm thấy gói khả dụng nào.")
        return
    print("\n[2/3] Danh sách gói khả dụng:")
    print("      %-3s %-6s %-30s %-16s %-18s %s" % ("#", "Loại", "SKU", "Offer ID", "Thời hạn", "Giá kỳ đầu"))
    print("      " + "-" * 92)
    for idx, item in enumerate(items, 1):
        kind_tag = "ULTRA" if item.get("kind") == "ultra" else "PRO"
        dur = months_label(item["months"]) if item["months"] > 0 else "-"
        print(
            "      %-3d %-6s %-30s %-16s %-18s %s"
            % (idx, kind_tag, item["product"], item["offerId"], dur, item["formatted"])
        )
    print("      " + "-" * 92)
    print("      Tổng cộng: %d Pro Trial + %d Ultra = %d mục" % (len(trials), len(ultras), len(items)))


REMOVE_ACCOUNT_JS = r'''
var TARGETS = __TARGETS__;
Java.perform(function() {
  try {
    var AT = Java.use("android.app.ActivityThread");
    var app = AT.currentApplication();
    if (!app) {
      send({ev: "error", message: "Khong lay duoc ApplicationContext cua GMS"});
      return;
    }
    var ctx = app.getApplicationContext();
    var AM = Java.use("android.accounts.AccountManager");
    var am = AM.get(ctx);
    var accs = am.getAccountsByType("com.google");
    var removed = [];
    var failed = [];
    for (var i = 0; i < accs.length; i++) {
      var acc = accs[i];
      var name = String(acc.name.value);
      if (TARGETS !== null && TARGETS.indexOf(name) === -1) {
        continue;
      }
      var ok = false;
      try {
        ok = Boolean(am.removeAccountExplicitly(acc));
      } catch (e1) {
        ok = false;
      }
      if (!ok) {
        try {
          var future = am.removeAccount.overload(
            "android.accounts.Account",
            "android.app.Activity",
            "android.accounts.AccountManagerCallback",
            "android.os.Handler"
          ).call(am, acc, null, null, null);
          var bundle = future.getResult();
          if (bundle) {
            ok = Boolean(bundle.getBoolean("booleanResult"));
          }
        } catch (e2) {
          ok = false;
        }
      }
      if (ok) {
        removed.push(name);
      } else {
        failed.push(name);
      }
    }
    send({ev: "done", removed: removed, failed: failed});
  } catch (err) {
    send({ev: "error", message: String(err)});
  }
});
'''


def _find_gms_pid(device_mod):
    for pkg in ("com.google.android.gms", "com.google.android.gms.persistent"):
        out = device_mod.sh("shell", "pidof %s" % pkg, timeout=10)
        for token in (out or "").split():
            if token.isdigit():
                return int(token)
    return 0


def remove_google_accounts(serial, accounts=None, frida_port=27042, timeout=30):
    """Xóa tài khoản Google (com.google) đang đăng nhập trên thiết bị ADB."""
    if not serial:
        raise ValueError("Chưa chọn thiết bị ADB.")
    adb = adb_path()
    if not has_working_adb(adb):
        raise RuntimeError("Không tìm thấy adb.exe hoạt động.")

    targets = [str(a).strip() for a in (accounts or []) if str(a).strip()] or None

    with SessionLease():
        before = device_accounts(adb, serial)
        if not before:
            print("[!] Thiết bị %s không có tài khoản Google nào đang đăng nhập." % serial)
            return {
                "serial": serial,
                "removed": [],
                "failed": [],
                "remaining": [],
            }

        if targets is not None:
            matched = [email for email in before if email in targets]
            if not matched:
                print("[!] Không tìm thấy tài khoản chỉ định trên %s." % serial)
                return {
                    "serial": serial,
                    "removed": [],
                    "failed": [],
                    "remaining": before,
                }
            target_list = matched
        else:
            target_list = list(before)

        for p in (str(LIB_DIR), str(HERE)):
            if os.path.isdir(p) and p not in sys.path:
                sys.path.insert(0, p)

        import frida
        import plan_a_device as device_mod

        device_mod.ADB = adb
        device_mod.SERIAL = serial
        device_mod.pick_device = lambda: None
        device_mod.ensure_root()

        pid = _find_gms_pid(device_mod)
        if not pid:
            raise RuntimeError("Không tìm thấy tiến trình com.google.android.gms đang chạy trên %s." % serial)

        print("Đang xóa %d tài khoản Google trên %s: %s" % (len(target_list), serial, ", ".join(target_list)))
        session = None
        script = None
        done_event = threading.Event()
        result_box = {}

        try:
            device_mod.ensure_frida_server(frida_port)
            device_mod.sh("forward", "tcp:%d" % frida_port, "tcp:%d" % frida_port)
            remote = frida.get_device_manager().add_remote_device("127.0.0.1:%d" % frida_port)
            session = remote.attach(pid)
            js_source = REMOVE_ACCOUNT_JS.replace("__TARGETS__", json.dumps(target_list))
            script = session.create_script(js_source)

            def _on_msg(message, _data):
                if message.get("type") == "send":
                    result_box["payload"] = message.get("payload") or {}
                else:
                    result_box["payload"] = {"ev": "error", "message": str(message)}
                done_event.set()

            script.on("message", _on_msg)
            script.load()
            if not done_event.wait(timeout):
                raise RuntimeError("Quá thời gian chờ GMS xóa tài khoản.")
        finally:
            if script is not None:
                try:
                    script.unload()
                except Exception:
                    pass
            if session is not None:
                try:
                    session.detach()
                except Exception:
                    pass
            try:
                device_mod.stop_frida_server()
            except Exception:
                pass

        payload = result_box.get("payload") or {}
        if payload.get("ev") == "error":
            raise RuntimeError("Xóa tài khoản thất bại: %s" % payload.get("message", "lỗi không xác định"))

        removed = list(payload.get("removed") or [])
        failed = list(payload.get("failed") or [])

        # Dừng Play Store và Google One để làm sạch cache phiên tài khoản cũ.
        for pkg in ("com.google.android.apps.subscriptions.red", "com.android.vending"):
            _run([adb, "-s", serial, "shell", "-n", "am", "force-stop", pkg], timeout=10)

        time.sleep(0.6)
        remaining = device_accounts(adb, serial)
        print("[OK] Đã xóa: %s | Còn lại: %s" % (removed or "(trống)", remaining or "(trống)"))
        return {
            "serial": serial,
            "removed": removed,
            "failed": failed,
            "remaining": remaining,
        }


def choose_serial(explicit):
    devices = list_devices(dedupe=not bool(explicit))
    if explicit:
        if explicit not in devices:
            adb = adb_path()
            _run([adb, "connect", explicit], timeout=8)
            devices = list_devices(dedupe=False)
            if explicit not in devices:
                return None, devices
        return explicit, devices
    if not devices:
        return None, devices
    return devices[0], devices


def main(argv=None):
    configure_console()
    ap = argparse.ArgumentParser(description="Google AI Ultra Manager CLI")
    ap.add_argument("--serial", default=None, help="Serial thiết bị ADB, ví dụ 127.0.0.1:16384")
    ap.add_argument("--mode", default=MODE_ULTRA_30TB, choices=[MODE_ULTRA_30TB, MODE_ULTRA_20TB, MODE_PRO_ONLY],
                    help="Chế độ quét gói")
    ap.add_argument("--scan", action="store_true", help="Chỉ quét và in danh sách, không mở thanh toán")
    ap.add_argument("--env", action="store_true", help="Chỉ kiểm tra môi trường")
    ap.add_argument("--include-15-18", action="store_true", help="Không lọc bỏ các gói 15/18 tháng")
    ap.add_argument("--skus", default=None, help="SKU bổ sung (cách nhau bằng dấu phẩy)")
    ap.add_argument("--list-devices", action="store_true", help="Liệt kê các thiết bị đang online")
    ap.add_argument("--remove-account", action="store_true", help="Xóa tài khoản Google đang đăng nhập trên thiết bị")
    ap.add_argument("--account", default=None, help="Email Google cụ thể cần xóa (mặc định xóa tất cả)")
    args = ap.parse_args(argv)

    if args.list_devices:
        infos = list_device_infos()
        if not infos:
            print("Không tìm thấy thiết bị ADB nào đang trực tuyến.")
            return 1
        for info in infos:
            print("  " + info["label"])
        return 0

    if args.env:
        env = run_env_check(args.serial)
        return 0 if env["ok"] else 1

    serial, _ = choose_serial(args.serial)
    if not serial:
        print("[ERROR] Không có thiết bị ADB nào trực tuyến.")
        return 1

    if args.remove_account:
        try:
            targets = [args.account.strip()] if args.account and args.account.strip() else None
            res = remove_google_accounts(serial, accounts=targets)
            if res["failed"]:
                print("[WARN] Không xóa được: %s" % ", ".join(res["failed"]))
                return 1
            return 0
        except Exception as exc:
            print("[ERROR] %s" % exc)
            return 1

    print("Thiết bị: %s\n" % serial)

    bridge_mod = load_bridge(serial)
    try:
        with SessionLease(), bridge_mod.FridaBridge() as bridge:
            result = scan_offers(
                bridge,
                mode=args.mode,
                exclude_invalid_months=not args.include_15_18,
                extra_skus=args.skus,
            )
            print_scan_result(result)
            if args.scan:
                print("\n(--scan: chỉ quét, không mở thanh toán Google Play)")
                return 0
            items = result["offers"]
            if not items:
                return 1
            msg = build_launch_message(items, ensure_ultra_last=True)
            print("\n[3/3] Đang mở thanh toán Google Play (%d mục, stage=%s)..." % (len(msg["items"]), msg["stage"]))
            resp = bridge.launch(msg)
            if not isinstance(resp, dict) or resp.get("code") != 0:
                print("[ERROR] Mở thanh toán thất bại: %s" % resp)
                return 1
            print("[OK] Đã mở thanh toán trên giả lập. Hãy kiểm tra giá và tự bấm Đăng ký trên màn hình.")
            return 0
    except Exception as exc:
        print("\n[ERROR] %s" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
