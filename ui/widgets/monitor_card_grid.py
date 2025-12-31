# -*- coding: utf-8 -*-

from typing import Dict, Optional, Set

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QWidget,
    QScrollArea,
    QGridLayout,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QFrame,
    QPushButton,
    QProgressBar,
    QSlider,
    QApplication,
    QDoubleSpinBox,
)


class MonitorCardGrid(QWidget):
    execute_requested = pyqtSignal(str, str)  # (symbol, action) action: close_long/close_short
    symbol_clicked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: Dict[str, dict] = {}
        self._selected_symbols: Set[str] = set()
        self._cols = 3
        self._card_w = 250
        self._gap = 8

        # 性能：监控卡片的“箱体(压/现/支 + 拉杆)”展示会带来大量UI刷新与数据计算。
        # 当前默认关闭，仅保留核心信息（盈亏/布林/ACT）。
        self._show_box_ui = False

        self._cards: Dict[str, QWidget] = {}
        self._refs: Dict[str, dict] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        root.addWidget(self._scroll, 1)

        self._inner = QWidget()
        self._grid = QGridLayout(self._inner)
        self._grid.setContentsMargins(10, 10, 10, 10)
        self._grid.setHorizontalSpacing(self._gap)
        self._grid.setVerticalSpacing(self._gap)
        self._scroll.setWidget(self._inner)

        self.setStyleSheet(
            "QScrollArea{background:transparent;}"
        )

    def get_selected_symbols(self) -> set:
        try:
            return set(self._selected_symbols or set())
        except Exception:
            return set()

    def set_selected_symbols(self, symbols: set):
        try:
            self._selected_symbols = set([str(s).upper() for s in (symbols or set())])
        except Exception:
            self._selected_symbols = set()
        self._apply_selection_to_cards()

    def _toggle_selected_symbol(self, symbol: str):
        try:
            s = str(symbol).upper()
            if s in (self._selected_symbols or set()):
                self._selected_symbols.discard(s)
            else:
                self._selected_symbols.add(s)
        except Exception:
            pass
        self._apply_selection_to_cards()

    def clear_selection_state(self):
        try:
            self._selected_symbols = set()
        except Exception:
            pass
        self._apply_selection_to_cards()

    def clear_data(self):
        self._data = {}
        self._remove_all_cards()

    def update_monitored_positions(self, monitored_data: dict):
        self._data = monitored_data or {}
        self._sync_cards_with_data()
        self._ensure_card_types()
        self._relayout_cards(force=True)
        self._apply_all_dynamic_updates()

    def refresh_dynamic_only(self, monitored_data: dict):
        self._data = monitored_data or {}
        self._ensure_card_types()
        self._apply_all_dynamic_updates()

    def _ensure_card_types(self):
        """Ensure card widget type matches current data (locked/unlocked).

        When a symbol flips between locked and unlocked (e.g., one leg got closed),
        we must rebuild the widget; dynamic-only updates can't change the layout.
        """
        data_keys = set([str(s).upper() for s in (self._data or {}).keys()]) if isinstance(self._data, dict) else set()
        for sym in sorted(list(data_keys)):
            try:
                d = (self._data or {}).get(sym, {}) if isinstance(self._data, dict) else {}
                if not isinstance(d, dict):
                    d = {}
                want_locked = bool(d.get('is_locked', False))
                refs = (self._refs or {}).get(sym)
                have_locked = None
                if isinstance(refs, dict):
                    have_locked = refs.get('_is_locked', None)

                if sym in (self._cards or {}) and (have_locked is not None) and bool(have_locked) == bool(want_locked):
                    continue

                if sym in (self._cards or {}) and (have_locked is None):
                    # legacy cards (no type marker) -> rebuild once
                    pass

                # Replace existing card if present, or build missing one.
                try:
                    old = (self._cards or {}).get(sym)
                    if old is not None:
                        try:
                            self._grid.removeWidget(old)
                        except Exception:
                            pass
                        try:
                            old.setParent(None)
                            old.deleteLater()
                        except Exception:
                            pass
                except Exception:
                    pass

                try:
                    if sym in (self._cards or {}):
                        self._cards.pop(sym, None)
                    if sym in (self._refs or {}):
                        self._refs.pop(sym, None)
                except Exception:
                    pass

                card = self._build_card(sym, d, int(self._card_w))
                try:
                    self._cards[sym] = card
                except Exception:
                    pass
                try:
                    if sym in (self._refs or {}) and isinstance(self._refs.get(sym), dict):
                        self._refs[sym]['_is_locked'] = bool(want_locked)
                except Exception:
                    pass
                try:
                    card.setMinimumWidth(int(self._card_w))
                    card.setMaximumWidth(int(self._card_w))
                except Exception:
                    pass
                try:
                    card.setProperty('selected', str(sym).upper() in (self._selected_symbols or set()))
                except Exception:
                    pass
            except Exception:
                pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        try:
            cols = self._calc_cols()
            card_w = self._calc_card_width(int(cols))
            changed = (int(cols) != int(self._cols)) or (int(card_w) != int(self._card_w))
            self._cols = int(cols)
            self._card_w = int(card_w)
            if changed:
                self._apply_card_widths()
                self._relayout_cards(force=True)
        except Exception:
            pass

    def _calc_cols(self) -> int:
        try:
            vw = int(self._scroll.viewport().width() or self.width() or 0)
        except Exception:
            vw = int(self.width() or 0)

        if vw <= 0:
            return int(self._cols)

        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12

        scale = max(0.9, min(2.0, float(base_pt) / 12.0))
        min_card_w = int(max(170, min(320, 200 * scale)))

        try:
            l, t, r, b = self._grid.getContentsMargins()
        except Exception:
            l = r = 10

        usable = max(0, int(vw) - int(l) - int(r))
        denom = max(1, int(min_card_w) + int(self._gap))
        cols = max(1, int((usable + int(self._gap)) / denom))
        return int(max(1, min(5, cols)))

    def _calc_card_width(self, cols: int) -> int:
        try:
            vw = int(self._scroll.viewport().width() or self.width() or 0)
        except Exception:
            vw = int(self.width() or 0)
        if vw <= 0:
            return int(self._card_w)

        try:
            l, t, r, b = self._grid.getContentsMargins()
        except Exception:
            l = r = 10
        usable = max(0, int(vw) - int(l) - int(r) - int(self._gap) * (int(cols) - 1))
        w = int(usable / int(cols)) if cols > 0 else int(self._card_w)
        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12
        scale = max(0.9, min(2.0, float(base_pt) / 12.0))
        min_w = int(max(160, min(320, 190 * scale)))
        max_w = int(max(200, min(320, 240 * scale)))
        try:
            w2 = int(min(int(w), int(max_w)))
        except Exception:
            w2 = int(w)
        return max(min_w, w2)

    def _clear_grid(self):
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _clear_grid_layout_only(self):
        """Clear layout items without deleting widgets (widgets are owned by self._cards)."""
        while self._grid.count():
            item = self._grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(self._inner)

    def _apply_selection_to_cards(self):
        for sym, w in (self._cards or {}).items():
            try:
                if w is None:
                    continue
                w.setProperty('selected', str(sym).upper() in (self._selected_symbols or set()))
                try:
                    w.setStyleSheet(w.styleSheet())
                except Exception:
                    pass
            except Exception:
                pass

    def _remove_all_cards(self):
        try:
            self._clear_grid_layout_only()
        except Exception:
            pass
        for sym, w in list((self._cards or {}).items()):
            try:
                w.setParent(None)
                w.deleteLater()
            except Exception:
                pass
        self._cards = {}
        self._refs = {}

    def _apply_card_widths(self):
        for sym, w in (self._cards or {}).items():
            try:
                w.setMinimumWidth(int(self._card_w))
                w.setMaximumWidth(int(self._card_w))
            except Exception:
                pass

    def _sync_cards_with_data(self):
        data_keys = set([str(s).upper() for s in (self._data or {}).keys()]) if isinstance(self._data, dict) else set()

        # remove
        for sym in list((self._cards or {}).keys()):
            if str(sym).upper() not in data_keys:
                try:
                    w = self._cards.pop(sym, None)
                    self._refs.pop(sym, None)
                    if w is not None:
                        self._grid.removeWidget(w)
                        w.setParent(None)
                        w.deleteLater()
                except Exception:
                    pass

        # add
        for sym in sorted(list(data_keys)):
            if sym in (self._cards or {}):
                continue
            d = (self._data or {}).get(sym, {}) if isinstance(self._data, dict) else {}
            if not isinstance(d, dict):
                d = {}
            card = self._build_card(sym, d, int(self._card_w))
            self._cards[sym] = card
            try:
                if sym in (self._refs or {}) and isinstance(self._refs.get(sym), dict):
                    self._refs[sym]['_is_locked'] = bool(d.get('is_locked', False))
            except Exception:
                pass

    def _relayout_cards(self, force: bool = False):
        try:
            cols = int(self._cols)
        except Exception:
            cols = 3
        if cols <= 0:
            cols = 3

        try:
            self._clear_grid_layout_only()
        except Exception:
            self._clear_grid()
            return

        row = 0
        col = 0
        for sym in sorted(list((self._cards or {}).keys())):
            w = (self._cards or {}).get(sym)
            if w is None:
                continue
            self._grid.addWidget(w, row, col)
            col += 1
            if col >= cols:
                col = 0
                row += 1
        self._grid.setRowStretch(row + 1, 1)

    def _apply_all_dynamic_updates(self):
        for sym in sorted(list((self._data or {}).keys())):
            d = (self._data or {}).get(sym, {}) if isinstance(self._data, dict) else {}
            if not isinstance(d, dict):
                d = {}
            self._apply_dynamic_update(str(sym).upper(), d)

    def _apply_dynamic_update(self, symbol: str, data: dict):
        refs = (self._refs or {}).get(symbol)
        if not isinstance(refs, dict):
            return

        is_locked = bool(data.get('is_locked', False))
        if is_locked:
            self._apply_dynamic_locked(symbol, data, refs)
        else:
            self._apply_dynamic_unlocked(symbol, data, refs)

    def _apply_dynamic_unlocked(self, symbol: str, data: dict, refs: dict):
        try:
            meet_ok = bool(data.get('meet_criteria', False))
        except Exception:
            meet_ok = False

        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12
        try:
            pt_tiny = max(7, int(round(float(base_pt) * 0.72)))
        except Exception:
            pt_tiny = 9
        pt_title = int(pt_tiny)
        pt_mid = int(pt_tiny)

        # symbol style
        try:
            lbl_sym = refs.get('lbl_sym')
            if lbl_sym is not None:
                color = "#F59E0B" if meet_ok else "#111827"
                lbl_sym.setStyleSheet(
                    f"font-size:{pt_title}pt;font-weight:500;color:{color};background:transparent;border:none;padding:0;"
                )
        except Exception:
            pass

        # chip text
        chip_text = '未锁仓'
        try:
            chip = refs.get('chip')
            if chip is not None:
                chip.setText(chip_text)
                try:
                    chip.setStyleSheet(
                        f"font-size:{pt_title}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;"
                    )
                except Exception:
                    pass
        except Exception:
            pass

        try:
            lab_sum = refs.get('lab_sum')
            if lab_sum is not None:
                s0 = str(data.get('auto_trigger_summary') or '').strip()
                lab_sum.setText(s0)
                try:
                    lab_sum.setVisible(bool(s0))
                except Exception:
                    pass
        except Exception:
            pass

        net_val = None
        try:
            lp = float(data.get('long_pnl', 0) or 0)
            sp = float(data.get('short_pnl', 0) or 0)
            net_val = float(lp) + float(sp)
        except Exception:
            net_val = None
        try:
            lab_net = refs.get('lab_net')
            if lab_net is not None:
                pnl_txt = '—'
                if net_val is not None:
                    pnl_txt = f"{float(net_val):+.2f}U"
                lab_net.setText(pnl_txt)
                c = "#065F46" if (net_val is not None and float(net_val) >= 0) else "#991B1B"
                lab_net.setStyleSheet(
                    f"font-size:{pt_mid}pt;font-weight:600;color:{c};background:transparent;border:none;padding:0;"
                )
        except Exception:
            pass

        show_box = bool(getattr(self, '_show_box_ui', False))
        if not show_box:
            # hide box widgets
            try:
                for k in ('slider', 'tag_high', 'tag_cur', 'tag_low', 'val_high', 'val_cur', 'val_low'):
                    w = refs.get(k)
                    if w is not None:
                        w.setVisible(False)
            except Exception:
                pass
        else:
            # slider + prices
            cur = data.get('current_price', 0)
            l_grid = data.get('l_grid', 0)
            h_grid = data.get('h_grid', 0)
            try:
                box_pct = data.get('box_pos_pct', None)
            except Exception:
                box_pct = None
            try:
                if refs.get('val_high') is not None:
                    refs.get('val_high').setVisible(True)
                    refs.get('val_high').setText(self._fmt_price(h_grid))
                    try:
                        refs.get('val_high').setStyleSheet(
                            f"font-size:{pt_tiny}pt;color:#111827;background:transparent;border:none;padding:0;"
                        )
                    except Exception:
                        pass
                if refs.get('val_cur') is not None:
                    refs.get('val_cur').setVisible(True)
                    cur_txt = self._fmt_price(cur)
                    try:
                        if box_pct is not None:
                            cur_txt = f"{cur_txt} ({float(box_pct):.0f}%)"
                    except Exception:
                        pass
                    refs.get('val_cur').setText(cur_txt)
                    try:
                        refs.get('val_cur').setStyleSheet(
                            f"font-size:{pt_tiny}pt;color:#111827;background:transparent;border:none;padding:0;"
                        )
                    except Exception:
                        pass
                if refs.get('val_low') is not None:
                    refs.get('val_low').setVisible(True)
                    refs.get('val_low').setText(self._fmt_price(l_grid))
                    try:
                        refs.get('val_low').setStyleSheet(
                            f"font-size:{pt_tiny}pt;color:#111827;background:transparent;border:none;padding:0;"
                        )
                    except Exception:
                        pass
                for k, color in [('tag_high', '#DC2626'), ('tag_cur', '#6B7280'), ('tag_low', '#16A34A')]:
                    try:
                        if refs.get(k) is not None:
                            refs.get(k).setVisible(True)
                            refs.get(k).setStyleSheet(
                                f"font-size:{pt_tiny}pt;color:{color};background:transparent;border:none;padding:0;"
                            )
                    except Exception:
                        continue
            except Exception:
                pass
            try:
                slider = refs.get('slider')
                if slider is not None:
                    slider.setVisible(True)
                    lf = float(l_grid or 0)
                    hf = float(h_grid or 0)
                    cf = float(cur or 0)
                    if lf > 0 and hf > lf and cf > 0:
                        v = int(round((cf - lf) / (hf - lf) * 1000.0))
                        v = max(0, min(1000, v))
                    else:
                        v = 0
                    slider.setValue(int(v))
            except Exception:
                pass

        # ACT（未平仓/单边卡片）：用 activatePrice/triggerPrice 做“激活”判定，避免与系统不一致
        trailing_price = data.get('trailing_price', '')
        trailing_activation_price = data.get('trailing_activation_price', '')
        trailing_trigger_price = data.get('trailing_trigger_price', '')
        planned_act_price = data.get('planned_trailing_activation_price', None)
        remain_side = data.get('remain_side', '')

        trailing_on = False
        try:
            trailing_on = bool(str(trailing_price or '').strip())
        except Exception:
            trailing_on = False

        act_txt = '—'
        if trailing_on:
            # 优先显示激活价（activatePrice），否则回退展示价格字段
            try:
                _ap_show = str(trailing_activation_price or '').strip() or str(trailing_price or '').strip()
                act_txt = _ap_show if _ap_show else '—'
            except Exception:
                act_txt = '—'
        elif planned_act_price is not None:
            try:
                act_txt = self._fmt_price(planned_act_price)
            except Exception:
                act_txt = str(planned_act_price)

        trail_status = '已挂单' if trailing_on else '未挂单'

        act_state = ''
        if trailing_on:
            try:
                # 1) 触发价存在 => 认为已激活（系统口径：triggerPrice 出现代表已触发）
                tp0 = str(trailing_trigger_price or '').strip()
                if tp0:
                    act_state = '已激活'
                else:
                    rs = str(remain_side or '').upper().strip()
                    cur_px = float(data.get('current_price') or 0)
                    ap0 = str(trailing_activation_price or '').strip() or str(trailing_price or '').strip()
                    try:
                        ap = float(ap0 or 0)
                    except Exception:
                        ap = 0.0
                    if cur_px > 0 and ap > 0:
                        if rs == 'LONG':
                            act_state = '已激活' if cur_px >= ap else '未激活'
                        elif rs == 'SHORT':
                            act_state = '已激活' if cur_px <= ap else '未激活'
            except Exception:
                act_state = ''

        try:
            lab_tr = refs.get('lab_tr')
            if lab_tr is not None:
                if act_state:
                    lab_tr.setText(f"ACT {act_txt}  状态:{trail_status}  激活:{act_state}")
                else:
                    lab_tr.setText(f"ACT {act_txt}  状态:{trail_status}")
        except Exception:
            pass
        try:
            btn = refs.get('btn_repair')
            if btn is not None:
                # 已挂单后：按钮改为“激活状态”展示，不再允许补跟踪
                if trailing_on:
                    txt = f"{act_state}" if act_state else "已挂单"
                    btn.setText(txt)
                    btn.setEnabled(False)
                else:
                    btn.setText('补跟踪')
                    btn.setEnabled(True)
        except Exception:
            pass

        # 拆止损
        try:
            spin_split = refs.get('spin_split_stop_loss')
            if spin_split is not None:
                try:
                    v0 = float(data.get('split_stop_loss_u', 0) or 0)
                except Exception:
                    v0 = 0.0
                try:
                    spin_split.setValue(max(0.0, v0))
                except Exception:
                    pass
        except Exception:
            pass

    def _apply_dynamic_locked(self, symbol: str, data: dict, refs: dict):
        # locked card currently updates basic dynamic fields only
        try:
            meet_ok = bool(data.get('meet_criteria', False))
        except Exception:
            meet_ok = False
        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12
        try:
            pt_tiny = max(7, int(round(float(base_pt) * 0.72)))
        except Exception:
            pt_tiny = 9
        pt_title = int(pt_tiny)
        pt_mid = int(pt_tiny)
        try:
            lbl_sym = refs.get('lbl_sym')
            if lbl_sym is not None:
                color = "#F59E0B" if meet_ok else "#111827"
                lbl_sym.setStyleSheet(
                    f"font-size:{pt_title}pt;font-weight:500;color:{color};background:transparent;border:none;padding:0;"
                )
        except Exception:
            pass
        try:
            lbl_lock = refs.get('lbl_lock')
            if lbl_lock is not None:
                lbl_lock.setStyleSheet(
                    f"font-size:{pt_title}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;"
                )
        except Exception:
            pass
        try:
            long_pnl = float(data.get('long_pnl', 0) or 0)
        except Exception:
            long_pnl = 0.0
        try:
            short_pnl = float(data.get('short_pnl', 0) or 0)
        except Exception:
            short_pnl = 0.0
        try:
            if refs.get('lab_lp') is not None:
                refs.get('lab_lp').setText(f"多 {long_pnl:+.2f}U")
                refs.get('lab_lp').setStyleSheet(
                    f"font-size:{pt_mid}pt;font-weight:600;color:#16A34A;background:transparent;border:none;padding:0;"
                )
            if refs.get('lab_sp') is not None:
                refs.get('lab_sp').setText(f"空 {short_pnl:+.2f}U")
                refs.get('lab_sp').setStyleSheet(
                    f"font-size:{pt_mid}pt;font-weight:600;color:#DC2626;background:transparent;border:none;padding:0;"
                )
        except Exception:
            pass
        show_box = bool(getattr(self, '_show_box_ui', False))
        if not show_box:
            try:
                for k in ('slider', 'tag_high', 'tag_cur', 'tag_low', 'val_high', 'val_cur', 'val_low'):
                    w = refs.get(k)
                    if w is not None:
                        w.setVisible(False)
            except Exception:
                pass
        else:
            cur = data.get('current_price', 0)
            l_grid = data.get('l_grid', 0)
            h_grid = data.get('h_grid', 0)
            try:
                if refs.get('val_high') is not None:
                    refs.get('val_high').setVisible(True)
                    refs.get('val_high').setText(self._fmt_price(h_grid))
                if refs.get('val_cur') is not None:
                    refs.get('val_cur').setVisible(True)
                    refs.get('val_cur').setText(self._fmt_price(cur))
                if refs.get('val_low') is not None:
                    refs.get('val_low').setVisible(True)
                    refs.get('val_low').setText(self._fmt_price(l_grid))
            except Exception:
                pass
            try:
                slider = refs.get('slider')
                if slider is not None:
                    slider.setVisible(True)
                    lf = float(l_grid or 0)
                    hf = float(h_grid or 0)
                    cf = float(cur or 0)
                    if lf > 0 and hf > lf and cf > 0:
                        v = int(round((cf - lf) / (hf - lf) * 1000.0))
                        v = max(0, min(1000, v))
                    else:
                        v = 0
                    slider.setValue(int(v))
            except Exception:
                pass

        try:
            lab_sum = refs.get('lab_sum')
            if lab_sum is not None:
                s0 = str(data.get('auto_trigger_summary') or '').strip()
                lab_sum.setText(s0)
                try:
                    lab_sum.setVisible(bool(s0))
                except Exception:
                    pass
        except Exception:
            pass

    def _sig_to_dir(self, sig: str) -> str:
        s = str(sig or '').strip()
        if s.startswith('看多'):
            return '多'
        if s.startswith('看空'):
            return '空'
        return '—'

    def _fmt_price(self, v) -> str:
        try:
            fv = float(v)
            if fv <= 0:
                return '—'
            if fv >= 100:
                return f"{fv:.2f}"
            if fv >= 1:
                return f"{fv:.4f}"
            return f"{fv:.6f}"
        except Exception:
            return '—'

    def _build_card(self, symbol: str, data: dict, card_w: int) -> QWidget:
        is_locked = bool(data.get('is_locked', False))
        if is_locked:
            return self._build_locked_card(symbol, data, card_w)

        return self._build_unlocked_card(symbol, data, card_w)

    def _build_unlocked_card(self, symbol: str, data: dict, card_w: int) -> QWidget:
        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12
        pt_title = max(8, int(round(float(base_pt) * 0.86)))
        pt_mid = max(8, int(round(float(base_pt) * 0.80)))
        pt_small = max(7, int(round(float(base_pt) * 0.76)))
        pt_tiny = max(7, int(round(float(base_pt) * 0.72)))

        meet_ok = bool(data.get('meet_criteria', False))

        cur = data.get('current_price', 0)
        net_realtime_u = data.get('net_realtime_u', None)

        trailing_price = data.get('trailing_price', '')
        planned_act_price = data.get('planned_trailing_activation_price', None)

        l_grid = data.get('l_grid', 0)
        h_grid = data.get('h_grid', 0)

        card = QFrame()
        card.setObjectName('monitorCard')
        try:
            card.setMinimumWidth(int(card_w))
            card.setMaximumWidth(int(card_w))
        except Exception:
            pass
        card.setStyleSheet(
            "QFrame#monitorCard{background:#FFFFFF;border:1px solid #E6E8EC;border-radius:10px;}"
            "QFrame#monitorCard[selected=\"true\"]{border:1px solid #93C5FD;}"
        )

        try:
            card.mousePressEvent = lambda _e, s=symbol: self._toggle_selected_symbol(s)
        except Exception:
            pass

        try:
            card.setMinimumHeight(160)
            card.setMaximumHeight(160)
        except Exception:
            pass

        root = QVBoxLayout(card)
        root.setContentsMargins(4, 3, 4, 3)
        root.setSpacing(1)

        try:
            s0 = str(data.get('auto_trigger_summary') or '').strip()
        except Exception:
            s0 = ''

        # 头部（新第2行）：币种名称 + 未锁仓 + 实际盈亏(已实现+浮动)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(3)

        lbl_sym = QLabel(symbol)
        lbl_sym.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl_sym.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;" + ("color:#F59E0B;" if meet_ok else "")
        )
        try:
            lbl_sym.mousePressEvent = lambda _e, s=symbol: self.symbol_clicked.emit(s)
        except Exception:
            pass

        chip_text = '未锁仓'

        chip = QLabel(chip_text)
        chip.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;"
        )

        net_val = None
        try:
            lp = float(data.get('long_pnl', 0) or 0)
            sp = float(data.get('short_pnl', 0) or 0)
            net_val = float(lp) + float(sp)
        except Exception:
            net_val = None
        pnl_txt = '—'
        try:
            if net_val is not None:
                pnl_txt = f"{net_val:+.2f}U"
        except Exception:
            pnl_txt = '—'
        lab_net = QLabel(pnl_txt)
        lab_net.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:600;background:transparent;border:none;padding:0;" + ("color:#065F46;" if (isinstance(net_val, (int, float)) and float(net_val) >= 0) else "color:#991B1B;")
        )

        top.addWidget(lbl_sym, 1)
        top.addWidget(chip)
        top.addWidget(lab_net)
        root.addLayout(top)

        # 第3行：套用锁仓箱体（拉杆 + 压现支）
        slider = QSlider(Qt.Horizontal)
        try:
            slider.setMinimum(0)
            slider.setMaximum(1000)
            slider.setSingleStep(1)
            slider.setPageStep(10)
            slider.setEnabled(False)
        except Exception:
            pass
        try:
            slider.setFixedHeight(12)
        except Exception:
            pass
        try:
            lf = float(l_grid or 0)
            hf = float(h_grid or 0)
            cf = float(cur or 0)
            if lf > 0 and hf > lf and cf > 0:
                v = int(round((cf - lf) / (hf - lf) * 1000.0))
                v = max(0, min(1000, v))
            else:
                v = 0
            slider.setValue(int(v))
        except Exception:
            try:
                slider.setValue(0)
            except Exception:
                pass
        root.addWidget(slider)

        row_px = QWidget()
        row_px_ly = QHBoxLayout(row_px)
        row_px_ly.setContentsMargins(0, 0, 0, 0)
        row_px_ly.setSpacing(2)
        try:
            row_px.setFixedHeight(16)
        except Exception:
            pass

        def _tag_val(tag: str, val: str, color: str):
            w = QWidget()
            ly = QHBoxLayout(w)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(4)
            a = QLabel(tag)
            a.setStyleSheet(
                f"font-size:{pt_tiny}pt;color:{color};background:transparent;border:none;padding:0;"
            )
            b = QLabel(val)
            b.setStyleSheet(
                f"font-size:{pt_tiny}pt;color:#111827;background:transparent;border:none;padding:0;"
            )
            ly.addWidget(a)
            ly.addWidget(b)
            return w, a, b

        w_high, tag_high, lab_high = _tag_val('压', self._fmt_price(h_grid), '#DC2626')
        w_cur, tag_cur, lab_cur = _tag_val('现', self._fmt_price(cur), '#6B7280')
        w_low, tag_low, lab_low = _tag_val('支', self._fmt_price(l_grid), '#16A34A')
        row_px_ly.addWidget(w_high)
        row_px_ly.addWidget(w_cur)
        row_px_ly.addWidget(w_low)
        row_px_ly.addStretch(1)
        root.addWidget(row_px)

        # 第4行：跟踪委托价格/状态/补跟踪按钮
        trailing_activation_price = data.get('trailing_activation_price', '')
        trailing_trigger_price = data.get('trailing_trigger_price', '')
        trailing_on = False
        try:
            trailing_on = bool(str(trailing_price or '').strip())
        except Exception:
            trailing_on = False

        act_txt = '—'
        if trailing_on:
            try:
                _ap_show = str(trailing_activation_price or '').strip() or str(trailing_price or '').strip()
                act_txt = _ap_show if _ap_show else '—'
            except Exception:
                act_txt = '—'
        elif planned_act_price is not None:
            try:
                act_txt = self._fmt_price(planned_act_price)
            except Exception:
                act_txt = str(planned_act_price)
        trail_status = '已挂单' if trailing_on else '未挂单'

        tr_row = QWidget()
        tr_ly = QHBoxLayout(tr_row)
        tr_ly.setContentsMargins(0, 0, 0, 0)
        tr_ly.setSpacing(8)
        act_state = ''
        if trailing_on:
            try:
                tp0 = str(trailing_trigger_price or '').strip()
                if tp0:
                    act_state = '已激活'
                else:
                    rs = str(data.get('remain_side') or '').upper().strip()
                    cur_px = float(data.get('current_price') or 0)
                    ap0 = str(trailing_activation_price or '').strip() or str(trailing_price or '').strip()
                    try:
                        ap = float(ap0 or 0)
                    except Exception:
                        ap = 0.0
                    if cur_px > 0 and ap > 0:
                        if rs == 'LONG':
                            act_state = '已激活' if cur_px >= ap else '未激活'
                        elif rs == 'SHORT':
                            act_state = '已激活' if cur_px <= ap else '未激活'
            except Exception:
                act_state = ''

        lab_tr = QLabel(f"ACT {act_txt}  状态:{trail_status}" + (f"  激活:{act_state}" if act_state else ""))
        lab_tr.setStyleSheet(f"font-size:{pt_small}pt;color:#111827;font-family: ui-monospace, Consolas, monospace;")

        btn_repair = QPushButton('补跟踪')
        try:
            btn_repair.setFixedHeight(20)
        except Exception:
            pass
        btn_repair.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:600;padding:2px 10px;border-radius:8px;border:1px solid #E6E8EC;background:#fff;"
        )
        try:
            if trailing_on:
                txt = f"{act_state}" if act_state else "已挂单"
                btn_repair.setText(txt)
                btn_repair.setEnabled(False)
            else:
                btn_repair.setText('补跟踪')
                btn_repair.setEnabled(True)
        except Exception:
            pass
        btn_repair.clicked.connect(lambda _=None, s=symbol: self.execute_requested.emit(s, 'repair_trailing'))
        tr_ly.addWidget(lab_tr, 1)
        tr_ly.addWidget(btn_repair)
        root.addWidget(tr_row)

        try:
            s0 = str(data.get('auto_trigger_summary') or '').strip()
        except Exception:
            s0 = ''
        if s0:
            try:
                lab_sum = QLabel(s0)
                lab_sum.setWordWrap(True)
                lab_sum.setStyleSheet(f"font-size:{pt_tiny}pt;color:#6B7280;")
                root.addWidget(lab_sum)
            except Exception:
                pass

        # store refs
        try:
            self._refs[symbol] = {
                'lbl_sym': lbl_sym,
                'pt_title': int(pt_tiny),
                'pt_mid': int(pt_tiny),
                'chip': chip,
                'lab_net': lab_net,
                'slider': slider,
                'lab_tr': lab_tr,
                'btn_repair': btn_repair,
                'lab_sum': (lab_sum if 'lab_sum' in locals() else None),
                'tag_high': tag_high,
                'tag_cur': tag_cur,
                'tag_low': tag_low,
                'val_high': lab_high,
                'val_cur': lab_cur,
                'val_low': lab_low,
            }
        except Exception:
            pass

        return card

    def _build_locked_card(self, symbol: str, data: dict, card_w: int) -> QWidget:
        try:
            base_pt = int(QApplication.font().pointSize() or 12)
        except Exception:
            base_pt = 12
        pt_title = max(8, int(round(float(base_pt) * 0.86)))
        pt_mid = max(8, int(round(float(base_pt) * 0.80)))
        pt_small = max(7, int(round(float(base_pt) * 0.76)))
        pt_tiny = max(7, int(round(float(base_pt) * 0.72)))

        advice = str(data.get('advice') or '—')
        meet_ok = bool(data.get('meet_criteria', False))
        l_grid = data.get('l_grid', 0)
        h_grid = data.get('h_grid', 0)
        cur = data.get('current_price', 0)

        long_pnl = data.get('long_pnl', 0)
        short_pnl = data.get('short_pnl', 0)
        total_pnl = data.get('total_pnl', None)
        if total_pnl is None:
            try:
                total_pnl = float(long_pnl or 0) + float(short_pnl or 0)
            except Exception:
                total_pnl = None

        long_stop = data.get('long_stop_loss_price', data.get('stop_loss_price_long', ''))
        short_stop = data.get('short_stop_loss_price', data.get('stop_loss_price_short', ''))
        long_trailing = data.get('long_trailing_price', data.get('trailing_price_long', ''))
        short_trailing = data.get('short_trailing_price', data.get('trailing_price_short', ''))

        planned_long_act = data.get('planned_trailing_activation_price_long', None)
        planned_short_act = data.get('planned_trailing_activation_price_short', None)

        planned_long_qty = data.get('planned_trailing_qty_long', None)
        planned_short_qty = data.get('planned_trailing_qty_short', None)
        planned_long_u = data.get('planned_trailing_profit_trigger_u_long', None)
        planned_short_u = data.get('planned_trailing_profit_trigger_u_short', None)

        zd_range_pct = data.get('zd_range_pct', None)

        card = QFrame()
        card.setObjectName('monitorCard')
        try:
            card.setMinimumWidth(int(card_w))
            card.setMaximumWidth(int(card_w))
        except Exception:
            pass
        card.setStyleSheet(
            "QFrame#monitorCard{background:#FFFFFF;border:1px solid #E6E8EC;border-radius:10px;}"
            "QFrame#monitorCard[selected=\"true\"]{border:1px solid #93C5FD;}"
        )

        try:
            card.mousePressEvent = lambda _e, s=symbol: self._toggle_selected_symbol(s)
        except Exception:
            pass

        try:
            card.setMinimumHeight(160)
            card.setMaximumHeight(160)
        except Exception:
            pass

        root = QVBoxLayout(card)
        root.setContentsMargins(4, 3, 4, 3)
        root.setSpacing(1)

        try:
            s0 = str(data.get('auto_trigger_summary') or '').strip()
        except Exception:
            s0 = ''

        # 第1行（新）：币种名称 + 锁仓 + 多空实际盈亏
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(3)

        lbl_sym = QLabel(symbol)
        lbl_sym.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lbl_sym.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;" + ("color:#F59E0B;" if meet_ok else "")
        )
        try:
            lbl_sym.mousePressEvent = lambda _e, s=symbol: self.symbol_clicked.emit(s)
        except Exception:
            pass

        lbl_lock = QLabel('锁仓')
        lbl_lock.setStyleSheet(
            f"font-size:{pt_tiny}pt;font-weight:500;color:#111827;background:transparent;border:none;padding:0;"
        )

        def _fmt_u(v) -> str:
            try:
                return f"{float(v):+.2f}U"
            except Exception:
                return "—"

        lab_lp = QLabel(f"多 {_fmt_u(long_pnl)}")
        lab_lp.setStyleSheet(f"font-size:{pt_tiny}pt;font-weight:600;color:#16A34A;background:transparent;border:none;padding:0;")
        lab_sp = QLabel(f"空 {_fmt_u(short_pnl)}")
        lab_sp.setStyleSheet(f"font-size:{pt_tiny}pt;font-weight:600;color:#DC2626;background:transparent;border:none;padding:0;")

        top.addWidget(lbl_sym, 1)
        top.addWidget(lbl_lock)
        top.addWidget(lab_lp)
        top.addWidget(lab_sp)
        root.addLayout(top)

        slider = QSlider(Qt.Horizontal)
        try:
            slider.setMinimum(0)
            slider.setMaximum(1000)
            slider.setSingleStep(1)
            slider.setPageStep(10)
            slider.setEnabled(False)
        except Exception:
            pass
        try:
            slider.setFixedHeight(12)
        except Exception:
            pass
        try:
            lf = float(l_grid or 0)
            hf = float(h_grid or 0)
            cf = float(cur or 0)
            if lf > 0 and hf > lf and cf > 0:
                v = int(round((cf - lf) / (hf - lf) * 1000.0))
                v = max(0, min(1000, v))
            else:
                v = 0
            slider.setValue(int(v))
        except Exception:
            try:
                slider.setValue(0)
            except Exception:
                pass
        root.addWidget(slider)

        row_px = QWidget()
        row_px_ly = QHBoxLayout(row_px)
        row_px_ly.setContentsMargins(0, 0, 0, 0)
        row_px_ly.setSpacing(4)

        def _tag_val(tag: str, val: str, color: str):
            w = QWidget()
            ly = QHBoxLayout(w)
            ly.setContentsMargins(0, 0, 0, 0)
            ly.setSpacing(4)
            a = QLabel(tag)
            a.setStyleSheet(
                f"font-size:{pt_tiny}pt;color:{color};background:transparent;border:none;padding:0;"
            )
            b = QLabel(val)
            b.setStyleSheet(
                f"font-size:{pt_tiny}pt;color:#111827;background:transparent;border:none;padding:0;"
            )
            ly.addWidget(a)
            ly.addWidget(b)
            return w, a, b

        w_high, tag_high, lab_high = _tag_val('压', self._fmt_price(h_grid), '#DC2626')
        w_cur, tag_cur, lab_cur = _tag_val('现', self._fmt_price(cur), '#6B7280')
        w_low, tag_low, lab_low = _tag_val('支', self._fmt_price(l_grid), '#16A34A')
        row_px_ly.addWidget(w_high)
        row_px_ly.addWidget(w_cur)
        row_px_ly.addWidget(w_low)
        row_px_ly.addStretch(1)
        root.addWidget(row_px)

        try:
            if symbol not in (self._refs or {}):
                self._refs[symbol] = {}
            self._refs[symbol].update({
                'lbl_sym': lbl_sym,
                'lbl_lock': lbl_lock,
                'pt_title': int(pt_tiny),
                'pt_mid': int(pt_tiny),
                'slider': slider,
                'lab_lp': lab_lp,
                'lab_sp': lab_sp,
                'lab_sum': None,
                'tag_high': tag_high,
                'tag_cur': tag_cur,
                'tag_low': tag_low,
                'val_high': lab_high,
                'val_cur': lab_cur,
                'val_low': lab_low,
            })
        except Exception:
            pass

        def _fmt_px(v) -> str:
            if v is None:
                return '—'
            s = str(v).strip()
            if not s:
                return '—'
            try:
                fv = float(s)
                if fv <= 0:
                    return '—'
                return self._fmt_price(fv)
            except Exception:
                return s

        def _fmt_act(v) -> str:
            if v is None:
                return '—'
            try:
                return self._fmt_price(float(v))
            except Exception:
                return str(v)

        try:
            lab_sum = QLabel(s0)
            lab_sum.setWordWrap(False)
            lab_sum.setStyleSheet(f"font-size:{pt_tiny}pt;color:#6B7280;")
            try:
                lab_sum.setVisible(bool(str(s0 or '').strip()))
            except Exception:
                pass
            root.addWidget(lab_sum)
        except Exception:
            lab_sum = None

        try:
            if lab_sum is not None and symbol in (self._refs or {}):
                self._refs[symbol]['lab_sum'] = lab_sum
        except Exception:
            pass

        return card

    
