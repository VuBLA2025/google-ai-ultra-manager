# -*- coding: utf-8 -*-
import contextlib
import io
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from session_lock import SessionLease
import ultra_core
import ultra_manager as ultra_manager_mod
from ultra_manager import UltraManager
from ultra_session import UltraSession


def make_trial(product, months=2, offer_id=None):
    return {
        "product": product,
        "id": offer_id or ("trial-" + product),
        "token": "token-" + product,
        "title": "Google AI Pro",
        "phases": [{"micros": 0, "period": "P%dM" % months, "formatted": "US$0.00"}],
    }


def make_ultra(product="g1.ai.pro", formatted="JP¥32,000", micros=32000000000):
    return {
        "product": product,
        "id": "ultra-base",
        "token": "token-" + product,
        "title": "Google AI Ultra",
        "phases": [{"micros": micros, "period": "P1M", "formatted": formatted}],
    }


class FakeBridge:
    def __init__(self, rows, launch_response=None):
        self.rows = list(rows)
        self.launch_response = launch_response if launch_response is not None else {"code": 0}
        self.queried = []
        self.launched_messages = []
        self.entered = False
        self.closed = False

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *_args):
        self.closed = True

    def query(self, products):
        self.queried.append(list(products))
        wanted = set(products)
        return [row for row in self.rows if row["product"] in wanted]

    def launch(self, message):
        self.launched_messages.append(message)
        return dict(self.launch_response)


class CoreTests(unittest.TestCase):
    def test_period_and_labels(self):
        self.assertAlmostEqual(ultra_core.period_to_months("P12M"), 12.0)
        self.assertAlmostEqual(ultra_core.period_to_months("P1Y"), 12.0)
        self.assertEqual(ultra_core.months_label(12.0), "12 tháng (1 năm)")
        self.assertEqual(ultra_core.months_label(3.0), "3 tháng")

    def test_scan_offers_filters_15_18_and_puts_ultra_last(self):
        bridge = FakeBridge([
            make_ultra("g1.ai.pro", "JP¥32,000"),
            make_trial("g1.2tb.ai.12months_eft", 12),
            make_trial("g1.2tb.ai.15months_eft", 15),
            make_trial("g1.2tb.ai.18months_eft", 18),
            make_trial("g1.2tb.ai.2months_eft", 2),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            res = ultra_core.scan_offers(bridge, mode=ultra_core.MODE_ULTRA_30TB, exclude_invalid_months=True)
        self.assertEqual(
            [item["product"] for item in res["offers"]],
            ["g1.2tb.ai.2months_eft", "g1.2tb.ai.12months_eft", "g1.ai.pro"],
        )
        self.assertEqual(res["offers"][-1]["kind"], "ultra")
        self.assertEqual(
            [item["product"] for item in res["skipped"]],
            ["g1.2tb.ai.15months_eft", "g1.2tb.ai.18months_eft"],
        )

    def test_scan_offers_keeps_15_18_when_disabled_and_records_skipped_when_enabled(self):
        bridge = FakeBridge([
            make_trial("g1.2tb.ai.15months_eft", 15),
            make_trial("g1.2tb.ai.3months_eft", 3),
        ])
        with contextlib.redirect_stdout(io.StringIO()):
            res_kept = ultra_core.scan_offers(
                bridge,
                mode=ultra_core.MODE_PRO_ONLY,
                exclude_invalid_months=False,
            )
        self.assertEqual([x["product"] for x in res_kept["offers"]], ["g1.2tb.ai.3months_eft", "g1.2tb.ai.15months_eft"])

        # Gói mang tên khác nhưng thời hạn đúng 15 tháng vẫn bị lọc vào skipped
        weird_15 = make_trial("g1.custom.weird", 15)
        bridge2 = FakeBridge([weird_15, make_trial("g1.2tb.ai.3months_eft", 3)])
        with contextlib.redirect_stdout(io.StringIO()):
            res_filtered = ultra_core.scan_offers(
                bridge2,
                mode=ultra_core.MODE_PRO_ONLY,
                exclude_invalid_months=True,
                extra_skus="g1.custom.weird",
            )
        self.assertEqual([x["product"] for x in res_filtered["offers"]], ["g1.2tb.ai.3months_eft"])
        self.assertEqual([x["product"] for x in res_filtered["skipped"]], ["g1.custom.weird"])

    def test_order_for_checkout_and_launch_message(self):
        selected = [
            {"kind": "ultra", "product": "g1.ai.pro", "token": "tu"},
            {"kind": "trial", "product": "t1", "token": "t1"},
            {"kind": "trial", "product": "t2", "token": "t2"},
        ]
        msg_auto = ultra_core.build_launch_message(selected, ensure_ultra_last=True)
        self.assertEqual(msg_auto["stage"], "ultra-stack")
        self.assertEqual(msg_auto["expectedProducts"], ["t1", "t2", "g1.ai.pro"])

        msg_manual = ultra_core.build_launch_message(selected, ensure_ultra_last=False)
        self.assertEqual(msg_manual["expectedProducts"], ["g1.ai.pro", "t1", "t2"])

        msg_pro = ultra_core.build_launch_message(selected[1:], ensure_ultra_last=True)
        self.assertEqual(msg_pro["stage"], "trial-stack")

    def test_dedupe_devices_prefers_primary_mumu_port(self):
        devices = ["emulator-5554", "127.0.0.1:16384", "127.0.0.1:16448"]
        fps = {"emulator-5554": "abc", "127.0.0.1:16384": "abc", "127.0.0.1:16448": "xyz"}
        self.assertEqual(ultra_core._dedupe_devices(devices, fps), ["127.0.0.1:16384", "127.0.0.1:16448"])

    def test_device_accounts_parses_multiple_and_fallbacks(self):
        dumpsys_out = (
            "  Accounts: 2\n"
            "    Account {name=first@gmail.com, type=com.google}\n"
            "    Account {name=second@gmail.com, type=com.google}\n"
            "    Account {name=first@gmail.com, type=com.google}\n"
            "    Account {name=other, type=com.whatsapp}\n"
        )
        with patch("ultra_core._run", return_value=(0, dumpsys_out, "")):
            self.assertEqual(
                ultra_core.device_accounts("adb", "127.0.0.1:16384"),
                ["first@gmail.com", "second@gmail.com"],
            )
            self.assertEqual(ultra_core.device_account("adb", "127.0.0.1:16384"), "first@gmail.com")

        with patch(
            "ultra_core._run",
            side_effect=[
                (0, "Accounts: 0\n", ""),
                (0, "Row: 0 account_name=fallback@gmail.com, name=fallback@gmail.com\n", ""),
            ],
        ):
            self.assertEqual(ultra_core.device_accounts("adb", "127.0.0.1:16384"), ["fallback@gmail.com"])


class SessionTests(unittest.TestCase):
    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        lock_file = Path(self._temp_dir.name) / "session-test.lock"
        self._lease_patcher = patch("ultra_session.SessionLease", side_effect=lambda: SessionLease(lock_file))
        self._lease_patcher.start()
        self.bridge = FakeBridge([
            make_trial("g1.2tb.ai.2months_eft", 2),
            make_trial("g1.2tb.ai.6months_eft", 6),
            make_ultra("g1.ai.pro", "JP¥32,000"),
        ])
        self.session = UltraSession(lambda _serial: self.bridge)
        self.capture = contextlib.redirect_stdout(io.StringIO())
        self.capture.__enter__()

    def tearDown(self):
        self.session.close()
        self.capture.__exit__(None, None, None)
        self._lease_patcher.stop()
        self._temp_dir.cleanup()

    def test_scan_and_checkout_puts_ultra_last_and_guards_pending(self):
        res = self.session.scan("127.0.0.1:16384", mode=ultra_core.MODE_ULTRA_30TB)
        self.assertEqual(len(res["offers"]), 3)
        out = self.session.open_checkout_keys([
            ("g1.ai.pro", "ultra-base"),
            ("g1.2tb.ai.6months_eft", "trial-g1.2tb.ai.6months_eft"),
        ], ensure_ultra_last=True)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["has_ultra"])
        self.assertEqual(out["ultra_price"], "JP¥32,000")
        self.assertEqual(
            self.bridge.launched_messages[0]["expectedProducts"],
            ["g1.2tb.ai.6months_eft", "g1.ai.pro"],
        )
        with self.assertRaisesRegex(RuntimeError, "Thanh toán đã được mở"):
            self.session.open_checkout_keys([("g1.2tb.ai.2months_eft", "trial-g1.2tb.ai.2months_eft")])

        self.session.finish()
        self.assertTrue(self.bridge.closed)
        self.assertFalse(self.session.checkout_pending)
        self.assertEqual(len(self.session.offers), 3)

    def test_failed_scan_releases_bridge_and_lock(self):
        with patch.object(self.bridge, "query", side_effect=RuntimeError("mất kết nối")), \
             self.assertRaisesRegex(RuntimeError, "mất kết nối"):
            self.session.scan("127.0.0.1:16384")
        self.assertTrue(self.bridge.closed)
        self.assertIsNone(self.session.bridge)

    def test_session_lock_blocks_concurrent_holder(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = tmp + "\\test.lock"
            with SessionLease(lock_path):
                with self.assertRaises(RuntimeError):
                    with SessionLease(lock_path):
                        pass

    def test_remove_accounts_closes_session_and_guards_pending(self):
        self.session.scan("127.0.0.1:16384", mode=ultra_core.MODE_ULTRA_30TB)
        self.assertFalse(self.bridge.closed)
        expected = {"serial": "127.0.0.1:16384", "removed": ["a@gmail.com"], "failed": [], "remaining": []}
        with patch("ultra_core.remove_google_accounts", return_value=expected) as mock_remove:
            out = self.session.remove_accounts("127.0.0.1:16384")
        self.assertEqual(out, expected)
        mock_remove.assert_called_once_with("127.0.0.1:16384", accounts=None)
        self.assertTrue(self.bridge.closed)
        self.assertEqual(self.session.offers, [])

        self.session.scan("127.0.0.1:16384")
        self.session.checkout_pending = True
        with self.assertRaisesRegex(RuntimeError, "Đang có phiên thanh toán mở"):
            self.session.remove_accounts("127.0.0.1:16384")


class ManagerGuiTests(unittest.TestCase):
    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        lock_file = Path(self._temp_dir.name) / "gui-test.lock"
        self._lease_patcher = patch("ultra_session.SessionLease", side_effect=lambda: SessionLease(lock_file))
        self._lease_patcher.start()
        self.root = tk.Tk()
        self.root.withdraw()
        self.bridge = FakeBridge([
            make_trial("g1.2tb.ai.2months_eft", 2),
            make_trial("g1.2tb.ai.12months_eft", 12),
            make_ultra("g1.ai.pro", "JP¥32,000"),
        ])
        self.session = UltraSession(lambda _serial: self.bridge)
        self.manager = UltraManager(
            self.root,
            session=self.session,
            discovery=lambda: [{"serial": "127.0.0.1:16384", "account": "test@gmail.com", "booted": True,
                                "label": "127.0.0.1:16384 — test@gmail.com"}],
            env_checker=lambda serial: {"ok": True, "serial": serial or "127.0.0.1:16384",
                                        "account": "test@gmail.com", "checks": []},
            auto_refresh=False,
        )

    def _is_destroyed(self):
        try:
            return not self.root.winfo_exists()
        except tk.TclError:
            return True

    def tearDown(self):
        try:
            if self.manager and not self._is_destroyed():
                self.manager.pending = False
                self.manager.checkout_in_flight = False
                self.manager.close()
                self._wait_until(self._is_destroyed, timeout=3.0)
        finally:
            self._lease_patcher.stop()
            self._temp_dir.cleanup()

    def _wait_until(self, predicate, timeout=4.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.root.update()
            except tk.TclError:
                pass
            if predicate():
                return
            time.sleep(0.02)
        self.fail("Quá thời gian chờ trạng thái UI")

    def test_full_gui_workflow(self):
        self.manager.refresh_devices()
        self._wait_until(lambda: not self.manager.busy and self.manager.current_serial() == "127.0.0.1:16384")

        self.manager.check_environment()
        self._wait_until(lambda: not self.manager.busy and "đạt chuẩn" in self.manager.status.get())

        self.manager.scan()
        self._wait_until(lambda: not self.manager.busy and len(self.manager.offers) == 3)
        self.assertIn("2 Pro Trial (0đ) + 1 Ultra", self.manager.summary_var.get())

        # Bỏ chọn Ultra bằng nút Chỉ chọn Pro
        self.manager.select_pro_only()
        selected = self.manager.selected_indices()
        self.assertEqual([self.manager.offers[i]["kind"] for i in selected], ["trial", "trial"])
        self.assertIn("US$0.00", self.manager.summary_var.get())

        # Chọn lại tất cả và đổi vị trí Ultra lên đầu rồi đẩy xuống cuối
        self.manager.select_all(True)
        self.manager.move_offer(2, 0)
        self.assertEqual(self.manager.offers[self.manager.check_offer_indices[0]]["kind"], "ultra")
        self.manager.move_ultra_to_bottom()
        self.assertEqual(self.manager.offers[self.manager.check_offer_indices[-1]]["kind"], "ultra")

        # Mở thanh toán có xác nhận messagebox
        with patch("ultra_manager.messagebox.askyesno", return_value=True) as mock_confirm:
            self.manager.checkout(confirm_ultra=True)
            self._wait_until(lambda: not self.manager.busy and self.manager.pending)
            mock_confirm.assert_called_once()

        self.assertEqual(
            self.bridge.launched_messages[0]["expectedProducts"],
            ["g1.2tb.ai.2months_eft", "g1.2tb.ai.12months_eft", "g1.ai.pro"],
        )

        # Mở và kiểm tra hàng đợi Google One + cửa sổ nhật ký
        self.manager.google_one_queue.show()
        self.assertTrue(self.manager.google_one_queue.window.winfo_exists())
        self.manager.show_log()
        self.assertTrue(self.manager.log_window.winfo_exists())

        with patch("ultra_manager.messagebox.askyesno", return_value=True):
            self.manager.finish()
            self._wait_until(lambda: not self.manager.busy and not self.manager.pending)
        self.assertEqual(len(self.manager.offers), 3)

    def test_remove_account_clears_offers_and_refreshes_device_label(self):
        device_state = {
            "infos": [{
                "serial": "127.0.0.1:16384",
                "account": "test@gmail.com",
                "accounts": ["test@gmail.com"],
                "booted": True,
                "label": "127.0.0.1:16384 — test@gmail.com",
            }]
        }
        self.manager.worker.discovery = lambda: list(device_state["infos"])
        self.manager.refresh_devices()
        self._wait_until(lambda: not self.manager.busy and self.manager.current_serial() == "127.0.0.1:16384")

        self.manager.scan()
        self._wait_until(lambda: not self.manager.busy and len(self.manager.offers) == 3)

        def fake_remove(serial, accounts=None):
            device_state["infos"] = [{
                "serial": serial,
                "account": "",
                "accounts": [],
                "booted": True,
                "label": "%s — (chưa thấy tài khoản Google)" % serial,
            }]
            return {"serial": serial, "removed": ["test@gmail.com"], "failed": [], "remaining": []}

        with patch("ultra_core.remove_google_accounts", side_effect=fake_remove), \
             patch("ultra_manager.messagebox.askyesno", return_value=True) as mock_confirm:
            self.manager.remove_account(confirm=True)
            self._wait_until(
                lambda: (
                    not self.manager.busy
                    and not self.manager.offers
                    and "chưa thấy tài khoản Google" in self.manager.device_display.get()
                )
            )
            mock_confirm.assert_called_once()
        self.assertIn("Đã xóa tài khoản Google: test@gmail.com", self.manager.status.get())
        self.assertEqual(self.manager.device_accounts_map.get("127.0.0.1:16384"), [])

    def test_offer_list_auto_resizes_and_uses_compact_mode_for_many_offers(self):
        many_offers = [
            {
                "kind": "trial",
                "product": "g1.trial.%02d" % i,
                "offerId": "offer-%02d" % i,
                "token": "tok-%02d" % i,
                "period": "P%dM" % ((i % 12) + 1),
                "months": float((i % 12) + 1),
                "micros": 0,
                "formatted": "US$0.00",
                "title": "Google AI Pro",
            }
            for i in range(13)
        ] + [
            {
                "kind": "ultra",
                "product": "g1.ai.pro",
                "offerId": "ultra-base",
                "token": "tok-ultra",
                "period": "P1M",
                "months": 1.0,
                "micros": 32000000000,
                "formatted": "JP¥32,000",
                "title": "Google AI Ultra (30 TB)",
            }
        ]
        self.manager.render_offers(many_offers)
        self.assertEqual(len(self.manager.row_frames), 14)
        self.assertTrue(self.manager.row_frames[0]._styled[1])  # compact == True
        self.assertGreater(int(float(self.manager.canvas.cget("height"))), 220)
        self.assertTrue(self.manager.canvas.cget("scrollregion"))

        # Kiểm tra kéo thả và di chuyển dòng vẫn ổn định ở chế độ compact
        self.manager.start_drag(self.manager.row_frames[-1])
        self.manager.end_drag()
        self.assertTrue(self.manager.move_offer(13, 0))
        self.assertEqual(self.manager.offers[self.manager.check_offer_indices[0]]["kind"], "ultra")

    def test_donate_popup_loads_qr_and_copies_account(self):
        pref_file = Path(self._temp_dir.name) / ".donate_prefs.json"
        with patch.object(ultra_manager_mod, "DONATE_PREFS_PATH", pref_file):
            self.assertTrue(self.manager._should_show_donate_on_start())
            self.manager.show_donate()
            self.assertIsNotNone(self.manager.donate_window)
            self.assertTrue(self.manager.donate_window.winfo_exists())
            self.assertIsNotNone(self.manager.donate_image)
            self.assertGreater(self.manager.donate_image.width(), 0)
            self.assertGreater(self.manager.donate_image.height(), 0)

            self.manager._copy_donate_account()
            self.assertEqual(self.root.clipboard_get(), ultra_manager_mod.DONATE_ACCOUNT_RAW)
            self.assertIn("0263 4039 401", self.manager.donate_status.get())

            self.manager.donate_hide_var.set(True)
            self.manager._close_donate()
            self.assertIsNone(self.manager.donate_window)
            self.assertFalse(self.manager._should_show_donate_on_start())


if __name__ == "__main__":
    unittest.main()
