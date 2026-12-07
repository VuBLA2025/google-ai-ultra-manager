# -*- coding: utf-8 -*-
"""Quản lý vòng đời kết nối Frida/ADB và snapshot offer cho giao diện."""

from session_lock import SessionLease
import ultra_core


def connect_bridge(serial):
    return ultra_core.load_bridge(serial).FridaBridge()


class UltraSession:
    def __init__(self, bridge_factory=connect_bridge):
        self.bridge_factory = bridge_factory
        self.bridge = None
        self.serial = None
        self.mode = ultra_core.MODE_ULTRA_30TB
        self.exclude_invalid_months = True
        self.extra_skus = []
        self.offers = []
        self.skipped = []
        self.checkout_pending = False
        self.lease = None

    def scan(self, serial, mode=ultra_core.MODE_ULTRA_30TB, exclude_invalid_months=True, extra_skus=None):
        if self.checkout_pending:
            raise RuntimeError("Đang có phiên thanh toán mở. Hãy bấm Kết thúc phiên trước khi quét lại.")
        if not serial:
            raise ValueError("Hãy chọn một thiết bị đang hoạt động trước.")
        self.close()
        self.serial = serial
        self.mode = mode
        self.exclude_invalid_months = bool(exclude_invalid_months)
        self.extra_skus = ultra_core.parse_extra_skus(extra_skus)
        self.offers = []
        self.skipped = []
        return self.refresh_offers()

    def refresh_offers(self):
        if not self.serial:
            raise RuntimeError("Hãy chọn thiết bị trước khi quét gói.")
        self.lease = SessionLease()
        try:
            self.lease.__enter__()
            bridge = self.bridge_factory(self.serial)
            self.bridge = bridge
            bridge.__enter__()
            result = ultra_core.scan_offers(
                bridge,
                mode=self.mode,
                exclude_invalid_months=self.exclude_invalid_months,
                extra_skus=self.extra_skus,
            )
            if result is None:
                raise RuntimeError("Quét gói thất bại. Kiểm tra nhật ký và thử quét lại.")
            self.offers = [dict(row) for row in result.get("offers") or []]
            self.skipped = [dict(row) for row in result.get("skipped") or []]
            return {
                "offers": [dict(row) for row in self.offers],
                "skipped": [dict(row) for row in self.skipped],
            }
        except BaseException:
            self._release_bridge()
            raise

    def open_checkout_keys(self, offer_keys, ensure_ultra_last=True):
        if self.checkout_pending:
            raise RuntimeError("Thanh toán đã được mở. Bấm Kết thúc phiên trước khi mở đơn mới.")
        if not self.serial or not self.offers:
            raise RuntimeError("Hãy quét gói trước khi mở thanh toán.")
        if not offer_keys:
            raise ValueError("Hãy chọn ít nhất 1 gói.")

        unique_keys = list(dict.fromkeys(offer_keys))
        available_before = {
            (offer["product"], offer["offerId"]): offer for offer in self.offers
        }
        if any(key not in available_before for key in unique_keys):
            raise RuntimeError("Danh sách gói đã thay đổi. Hãy kiểm tra lại bảng và thử lại.")

        if self.bridge is None:
            self.refresh_offers()
        else:
            refreshed = ultra_core.scan_offers(
                self.bridge,
                mode=self.mode,
                exclude_invalid_months=self.exclude_invalid_months,
                extra_skus=self.extra_skus,
            )
            if refreshed is None:
                raise RuntimeError("Không thể kiểm tra lại offer trước khi mở thanh toán. Hãy kết thúc phiên và thử lại.")
            self.offers = [dict(row) for row in refreshed.get("offers") or []]
            self.skipped = [dict(row) for row in refreshed.get("skipped") or []]

        available_now = {
            (offer["product"], offer["offerId"]): offer for offer in self.offers
        }
        selected = [available_now.get(key) for key in unique_keys]
        if any(item is None for item in selected):
            raise RuntimeError("Một số gói vừa thay đổi trạng thái khả dụng. Bảng đã được làm mới, vui lòng kiểm tra lại.")

        ordered = ultra_core.order_for_checkout(selected, ensure_ultra_last=ensure_ultra_last)
        message = ultra_core.build_launch_message(ordered, ensure_ultra_last=ensure_ultra_last)
        ultras = [item for item in ordered if item.get("kind") == "ultra"]

        self.checkout_pending = True
        response = self.bridge.launch(message)
        if not isinstance(response, dict) or response.get("code") != 0:
            detail = response.get("message", response) if isinstance(response, dict) else response
            raise RuntimeError("Google Play không xác nhận đã mở thanh toán: %s" % detail)

        return {
            "count": len(ordered),
            "has_ultra": bool(ultras),
            "ultra_price": ultras[-1]["formatted"] if ultras else "US$0.00",
        }

    def remove_accounts(self, serial, accounts=None):
        """Ngắt phiên hiện tại và xóa tài khoản Google đang đăng nhập trên thiết bị."""
        if self.checkout_pending:
            raise RuntimeError("Đang có phiên thanh toán mở. Hãy bấm Kết thúc phiên trước khi xóa tài khoản.")
        if not serial:
            raise ValueError("Hãy chọn một thiết bị đang hoạt động trước.")
        self.close()
        return ultra_core.remove_google_accounts(serial, accounts=accounts)

    def finish(self):
        """Giải phóng kết nối thiết bị nhưng giữ nguyên danh sách gói đã quét."""
        self.checkout_pending = False
        self._release_bridge()

    def _release_bridge(self):
        bridge, self.bridge = self.bridge, None
        try:
            if bridge is not None:
                bridge.__exit__(None, None, None)
        finally:
            if self.lease is not None:
                self.lease.__exit__(None, None, None)
                self.lease = None

    def close(self):
        self._release_bridge()
        self.serial = None
        self.offers = []
        self.skipped = []
        self.checkout_pending = False
