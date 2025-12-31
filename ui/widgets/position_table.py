# -*- coding: utf-8 -*-
"""
持仓表格组件 - 支持锁仓标记和独立操作按钮
"""

from typing import Dict, List, Optional, Set
from PyQt5.QtWidgets import (QTableWidget, QTableWidgetItem, QHeaderView,
                             QPushButton, QHBoxLayout, QWidget, QCheckBox, QLabel, QSizePolicy)
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from ui.styles.dark_theme import DarkTheme


class PositionTable(QTableWidget):
    """持仓表格 - 支持锁仓标记和布林线监控勾选"""
    
    # 信号
    close_position_clicked = pyqtSignal(str, str, float, str)  # symbol, side, amount, position_side
    set_trailing_clicked = pyqtSignal(str, str, float, str)    # symbol, side, amount, position_side
    set_stop_loss_clicked = pyqtSignal(str, str, float, str)   # symbol, side, amount, position_side
    set_take_profit_clicked = pyqtSignal(str, str, float, str) # symbol, side, amount, position_side
    boll_monitor_toggled = pyqtSignal(str, bool)  # symbol, checked - 布林线监控勾选信号
    
    COLUMNS = ["选", "交易对", "方向", "数量", "开仓价", "当前价", "盈亏", "实际盈亏", "杠杆", "跟踪", "激活", "止损", "保证金"]
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_table()
        self._positions_data: List[Dict] = []
        self._locked_symbols: Set[str] = set()  # 锁仓币种集合
        self._monitored_symbols: Set[str] = set()  # 进入监控状态的币种
        self._monitor_info_map: Dict[str, str] = {}
        self._realized_pnl_map: Dict[str, float] = {}
        self._planned_trailing_act_map: Dict[str, float] = {}
        self._extra_columns_visible: bool = False
        self._row_key_to_row: Dict[str, int] = {}
        self._row_keys: List[str] = []

    def set_monitor_info_map(self, info_map: Dict[str, str]):
        try:
            self._monitor_info_map = dict(info_map or {})
        except Exception:
            self._monitor_info_map = {}
        if self._positions_data:
            self.update_positions(self._positions_data)

    def set_realized_pnl_map(self, pnl_map: Dict[str, float]):
        try:
            self._realized_pnl_map = dict(pnl_map or {})
        except Exception:
            self._realized_pnl_map = {}
        if self._positions_data:
            self.update_positions(self._positions_data)

    def set_planned_trailing_activation_map(self, act_map: Dict[str, float]):
        try:
            self._planned_trailing_act_map = dict(act_map or {})
        except Exception:
            self._planned_trailing_act_map = {}
        if self._positions_data:
            self.update_positions(self._positions_data)

    def set_extra_columns_visible(self, visible: bool):
        """保留方法以兼容旧代码，但不再有额外列"""
        pass

    def set_monitored_symbols(self, symbols: Set[str]):
        """设置进入监控状态的币种集合（用于高亮显示）"""
        self._monitored_symbols = set(symbols or [])
        # 刷新显示（重绘即可）
        if self._positions_data:
            self.update_positions(self._positions_data)
    
    def _setup_table(self):
        """设置表格"""
        self.setColumnCount(len(self.COLUMNS))
        self.setHorizontalHeaderLabels(self.COLUMNS)
        
        # 设置列宽
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        # 交易对列：交给 _auto_fit_columns 计算（避免 Stretch 挤压数字列导致省略号）
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Fixed)
        # 这些列不要用 ResizeToContents（会覆盖手动 setColumnWidth，导致自适应失效）
        header.setSectionResizeMode(3, QHeaderView.Interactive)
        header.setSectionResizeMode(4, QHeaderView.Interactive)
        header.setSectionResizeMode(5, QHeaderView.Interactive)
        header.setSectionResizeMode(9, QHeaderView.Fixed)
        header.setSectionResizeMode(10, QHeaderView.Fixed)
        header.setSectionResizeMode(11, QHeaderView.Fixed)
        header.setSectionResizeMode(12, QHeaderView.Fixed)

        self.setColumnWidth(0, 14)   # 选择（尽量缩小）
        self.setColumnWidth(1, 120)  # 交易对
        self.setColumnWidth(2, 28)   # 方向
        self.setColumnWidth(3, 70)   # 数量
        self.setColumnWidth(4, 80)   # 开仓价
        self.setColumnWidth(5, 80)   # 当前价
        self.setColumnWidth(6, 70)   # 盈亏
        self.setColumnWidth(7, 78)   # 实际盈亏
        self.setColumnWidth(8, 44)   # 杠杆
        self.setColumnWidth(9, 70)   # 跟踪
        self.setColumnWidth(10, 60)  # 激活
        self.setColumnWidth(11, 70)  # 止损
        self.setColumnWidth(12, 70)  # 保证金
        
        # 设置选择模式
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setAlternatingRowColors(True)

        vh = self.verticalHeader()
        vh.setVisible(False)
        vh.setDefaultSectionSize(26)
        self.horizontalHeader().setFixedHeight(32)  # 增加表头高度确保名称显示完整
        self.horizontalHeader().setMinimumHeight(32)
        
        # 设置表头字体
        header_font = self.horizontalHeader().font()
        header_font.setPointSize(9)
        self.horizontalHeader().setFont(header_font)
        
        # 禁止编辑
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        
        # 连接itemChanged信号，监听勾选状态变化
        self.itemChanged.connect(self._on_item_changed)
    
    def update_positions(self, positions: List[Dict]):
        """更新持仓数据，保持勾选状态"""
        # 保存当前勾选状态
        checked_keys = self._get_checked_keys()

        self._positions_data = positions or []
        self._detect_locked_symbols(self._positions_data)

        # 增量更新：已有行只更新动态字段，新增/减少行不全量重建，避免闪烁
        try:
            self.setUpdatesEnabled(False)
            self.blockSignals(True)

            new_keys: List[str] = []
            pos_by_key: Dict[str, Dict] = {}
            for p in (self._positions_data or []):
                try:
                    ps = p.get('position_side')
                    if not ps:
                        ps = p.get('positionSide')
                    ps = str(ps or '').upper().strip()
                    k = f"{p.get('symbol')}_{ps}"
                except Exception:
                    continue
                new_keys.append(k)
                pos_by_key[k] = p

            # 移除不存在的行（从后往前删，保持索引正确）
            old_keys = list(self._row_keys)
            for i in range(len(old_keys) - 1, -1, -1):
                k = old_keys[i]
                if k not in pos_by_key:
                    try:
                        if i < 0 or i >= self.rowCount():
                            continue
                        self.removeRow(i)
                    except Exception:
                        pass

            # 重建row映射（removeRow会导致row号变化）
            self._row_keys = []
            self._row_key_to_row = {}
            for row in range(self.rowCount()):
                # 通过当前行的symbol+side反推key（若没有则跳过）
                sym_item = self.item(row, 1)
                side_item = self.item(row, 2)
                if not sym_item or not side_item:
                    continue
                sym_text = (sym_item.text() or '').replace('🔒 ', '').strip()
                side_text = (side_item.text() or '').strip()
                pos_side = 'LONG' if side_text == '多' else 'SHORT'
                k = f"{sym_text}_{pos_side}"
                self._row_keys.append(k)
                self._row_key_to_row[k] = row

            # 追加新增行，并更新所有行动态字段
            for k in new_keys:
                if k not in self._row_key_to_row:
                    row = self.rowCount()
                    self.insertRow(row)
                    self._set_row_data(row, pos_by_key[k])
                    self._row_keys.append(k)
                    self._row_key_to_row[k] = row
                else:
                    row = self._row_key_to_row[k]
                    try:
                        if row < 0 or row >= self.rowCount():
                            row = self.rowCount()
                            self.insertRow(row)
                            self._set_row_data(row, pos_by_key[k])
                            self._row_keys.append(k)
                            self._row_key_to_row[k] = row
                        else:
                            self._update_row_dynamic(row, pos_by_key[k])
                    except Exception:
                        try:
                            row2 = self.rowCount()
                            self.insertRow(row2)
                            self._set_row_data(row2, pos_by_key[k])
                            self._row_keys.append(k)
                            self._row_key_to_row[k] = row2
                        except Exception:
                            pass

            # 恢复勾选状态
            self._restore_checked_keys(checked_keys)
        finally:
            try:
                self.blockSignals(False)
            except Exception:
                pass
            try:
                self.setUpdatesEnabled(True)
            except Exception:
                pass
            try:
                self.viewport().update()
            except Exception:
                pass

    def _get_exchange_margin_u(self, pos: Dict) -> float:
        try:
            if not isinstance(pos, dict):
                return 0.0
            for k in ('margin_u', 'position_initial_margin', 'isolated_margin', 'initial_margin'):
                try:
                    v = pos.get(k, None)
                    if v is None:
                        continue
                    v2 = float(v)
                    if v2 > 0:
                        return v2
                except Exception:
                    continue
        except Exception:
            return 0.0
        return 0.0

    def _update_row_dynamic(self, row: int, pos: Dict):
        """仅更新动态字段，避免重建控件导致闪烁"""
        try:
            symbol = pos.get('symbol', '')
            position_side = pos.get('position_side', '')
            if not position_side:
                position_side = pos.get('positionSide', '')
            position_side = str(position_side or '').upper().strip()
            amount = pos.get('amount', 0)
            entry_price = pos.get('entry_price', 0)
            mark_price = pos.get('mark_price', 0)
            pnl = pos.get('pnl', 0)
            leverage = pos.get('leverage', 1)
            is_locked = symbol in self._locked_symbols

            # 选择列：确保使用原生单元格复选框（兼容旧版本遗留的cellWidget色块）
            try:
                if self.cellWidget(row, 0) is not None:
                    self.removeCellWidget(row, 0)
            except Exception:
                pass
            try:
                sel_it = self.item(row, 0)
                if sel_it is None or not (sel_it.flags() & Qt.ItemIsUserCheckable):
                    sel_it = QTableWidgetItem('')
                    sel_it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
                    sel_it.setCheckState(Qt.Unchecked)
                    sel_it.setTextAlignment(Qt.AlignCenter)
                    self.setItem(row, 0, sel_it)
            except Exception:
                pass

            # 交易对（锁仓标记）
            symbol_text = f"🔒 {symbol}" if is_locked else symbol
            it = self.item(row, 1)
            if it is None:
                it = QTableWidgetItem(symbol_text)
                self.setItem(row, 1, it)
            it.setText(symbol_text)
            if is_locked:
                it.setToolTip("锁仓状态：同时持有多空双向仓位")

            # 当前价高亮（监控状态）
            mark_it = self.item(row, 5)
            if mark_it is None:
                mark_it = QTableWidgetItem("0")
                mark_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 5, mark_it)
            mark_it.setText(f"{mark_price:.6f}".rstrip('0').rstrip('.'))
            if symbol in self._monitored_symbols:
                mark_it.setForeground(QColor('#8a6d00'))
                mark_it.setBackground(QColor('#fff3b0'))
                f = mark_it.font()
                f.setBold(True)
                mark_it.setFont(f)
            else:
                mark_it.setForeground(QColor(DarkTheme.COLORS['text']))
                mark_it.setBackground(QColor(0, 0, 0, 0))
                f = mark_it.font()
                f.setBold(False)
                mark_it.setFont(f)

            # 数量/开仓价/盈亏/杠杆
            amt_it = self.item(row, 3)
            if amt_it is None:
                amt_it = QTableWidgetItem()
                amt_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 3, amt_it)
            amt_it.setText(f"{amount:.6f}".rstrip('0').rstrip('.'))

            entry_it = self.item(row, 4)
            if entry_it is None:
                entry_it = QTableWidgetItem()
                entry_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 4, entry_it)
            entry_it.setText(f"{entry_price:.6f}".rstrip('0').rstrip('.'))

            pnl_it = self.item(row, 6)
            if pnl_it is None:
                pnl_it = QTableWidgetItem()
                pnl_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 6, pnl_it)
            pnl_it.setText(f"{pnl:+.2f}U")
            pnl_it.setForeground(QColor(DarkTheme.get_profit_color(pnl)))

            # 实际盈亏（按symbol汇总，不区分腿）
            real_it = self.item(row, 7)
            if real_it is None:
                real_it = QTableWidgetItem()
                real_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 7, real_it)
            try:
                rv = float((self._realized_pnl_map or {}).get(str(symbol).upper(), 0.0) or 0.0)
            except Exception:
                rv = 0.0
            real_it.setText(f"{rv:+.2f}U")
            real_it.setForeground(QColor(DarkTheme.get_profit_color(rv)))

            lev_it = self.item(row, 8)
            if lev_it is None:
                lev_it = QTableWidgetItem()
                lev_it.setTextAlignment(Qt.AlignCenter)
                self.setItem(row, 8, lev_it)
            lev_it.setText(f"{leverage}x")

            # 跟踪/止损/止盈（实时刷新）
            trailing_price = pos.get('trailing_price', '')
            trailing_detail = pos.get('trailing_detail', '')
            tr_it = self.item(row, 9)
            if tr_it is None:
                tr_it = QTableWidgetItem('')
                tr_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 9, tr_it)
            tr_it.setText(str(trailing_price or ''))
            if trailing_price:
                tr_it.setForeground(QColor('#2ecc71'))
                tr_it.setToolTip(str(trailing_detail or ''))
            else:
                tr_it.setForeground(QColor(DarkTheme.COLORS['text']))
                tr_it.setToolTip('')

            # 激活（用于显示跟踪是否已激活；无跟踪单则显示计划激活价）
            act_it = self.item(row, 10)
            if act_it is None:
                act_it = QTableWidgetItem('')
                act_it.setTextAlignment(Qt.AlignCenter)
                self.setItem(row, 10, act_it)

            # 锁仓币对（同symbol有多空两腿）不显示“激活”（该列仅针对单腿跟踪委托）
            try:
                sym_u2 = str(symbol or '').upper().strip()
            except Exception:
                sym_u2 = ''
            is_locked = False
            try:
                is_locked = bool(sym_u2 and sym_u2 in (self._locked_symbols or set()))
            except Exception:
                is_locked = False

            if is_locked:
                act_it.setText('')
                act_it.setForeground(QColor(DarkTheme.COLORS['text']))
                act_it.setToolTip('')
            else:
                ps_u = str(position_side or '').upper().strip()
                act_price = 0.0
                try:
                    act_price = float(trailing_price or 0)
                except Exception:
                    act_price = 0.0
                if act_price <= 0:
                    try:
                        k = f"{str(symbol).upper()}_{ps_u}"
                        act_price = float((self._planned_trailing_act_map or {}).get(k, 0) or 0)
                    except Exception:
                        act_price = 0.0

                if act_price > 0:
                    activated = False
                    try:
                        mp = float(mark_price or 0)
                    except Exception:
                        mp = 0.0
                    try:
                        if ps_u == 'LONG':
                            activated = (mp > 0) and (mp >= float(act_price))
                        elif ps_u == 'SHORT':
                            activated = (mp > 0) and (mp <= float(act_price))
                    except Exception:
                        activated = False
                    act_it.setText('已激活' if activated else '未激活')
                    act_it.setForeground(QColor('#16a34a') if activated else QColor('#b45309'))
                    try:
                        act_it.setToolTip(f"ACT={float(act_price):.8f}".rstrip('0').rstrip('.'))
                    except Exception:
                        pass
                else:
                    act_it.setText('')
                    act_it.setForeground(QColor(DarkTheme.COLORS['text']))
                    act_it.setToolTip('')

            stop_loss_price = pos.get('stop_loss_price', '')
            stop_loss_detail = pos.get('stop_loss_detail', '')
            sl_it = self.item(row, 11)
            if sl_it is None:
                sl_it = QTableWidgetItem('')
                sl_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 11, sl_it)
            sl_it.setText(str(stop_loss_price or ''))
            if stop_loss_price:
                sl_it.setForeground(QColor('#e74c3c'))
                sl_it.setToolTip(str(stop_loss_detail or ''))
            else:
                sl_it.setForeground(QColor(DarkTheme.COLORS['text']))
                sl_it.setToolTip('')

            # 购买保证金（优先使用交易所返回的保证金，若无则估算）
            margin_u = 0.0
            try:
                margin_u = float(self._get_exchange_margin_u(pos) or 0.0)
            except Exception:
                margin_u = 0.0

            # 无交易所字段时才回退估算
            if float(margin_u or 0) <= 0:
                try:
                    amt_v = float(amount or 0)
                except Exception:
                    amt_v = 0.0
                try:
                    entry_v = float(entry_price or 0)
                except Exception:
                    entry_v = 0.0
                try:
                    lev_v = float(leverage or 1)
                except Exception:
                    lev_v = 1.0
                if lev_v <= 0:
                    lev_v = 1.0
                try:
                    margin_u = abs(amt_v) * entry_v / lev_v
                except Exception:
                    margin_u = 0.0

            mg_it = self.item(row, 12)
            if mg_it is None:
                mg_it = QTableWidgetItem('')
                mg_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(row, 12, mg_it)
            mg_it.setText(f"{margin_u:.2f}U")
            mg_it.setForeground(QColor(DarkTheme.COLORS['text']))
            try:
                mg_it.setToolTip("保证金(交易所返回优先；无字段才估算)")
            except Exception:
                pass

            # 监控摘要（按symbol展示，不区分腿）
            try:
                mi = self.item(row, 13)
                if mi is None:
                    mi = QTableWidgetItem('')
                    mi.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                    self.setItem(row, 13, mi)
                try:
                    txt = str((self._monitor_info_map or {}).get(symbol, '') or '')
                except Exception:
                    txt = ''
                mi.setText(txt)
            except Exception:
                pass

            # 操作列：如果当前可见，确保按钮控件存在（避免旧行没有cellWidget）
            try:
                if (not self.isColumnHidden(14)) and (self.cellWidget(row, 14) is None):
                    try:
                        w = QWidget(self.viewport())
                    except Exception:
                        w = QWidget(self)
                    lay = QHBoxLayout(w)
                    lay.setContentsMargins(0, 0, 0, 0)
                    lay.setSpacing(4)
                    lay.addStretch()

                    self.setCellWidget(row, 14, w)
            except Exception:
                pass

            try:
                bg = QColor('#fffde7') if (not bool(is_locked)) else QColor(0, 0, 0, 0)
                for c in range(self.columnCount()):
                    if c == 5 and (symbol in self._monitored_symbols):
                        continue
                    itc = self.item(row, c)
                    if itc is not None:
                        itc.setBackground(bg)
            except Exception:
                pass

            # 保持方向列/颜色（方向本身不会频繁变化，但币对新增时会创建）
            side_it = self.item(row, 2)
            if side_it is not None:
                if position_side == "LONG":
                    side_it.setText("多")
                    side_it.setForeground(QColor(DarkTheme.COLORS['profit']))
                elif position_side == "SHORT":
                    side_it.setText("空")
                    side_it.setForeground(QColor(DarkTheme.COLORS['loss']))
        except Exception:
            return
    
    def _get_checked_keys(self) -> Set[str]:
        """获取当前勾选的持仓key (symbol+position_side)"""
        checked = set()
        for row in range(self.rowCount()):
            it = self.item(row, 0)
            if it is None:
                continue
            try:
                if it.checkState() != Qt.Checked:
                    continue
            except Exception:
                continue
            try:
                sym_it = self.item(row, 1)
                side_it = self.item(row, 2)
                if not sym_it or not side_it:
                    continue
                sym_text = (sym_it.text() or '').replace('🔒 ', '').strip()
                side_text = (side_it.text() or '').strip()
                ps = 'LONG' if side_text == '多' else 'SHORT'
                key = f"{sym_text}_{ps}"
                checked.add(key)
            except Exception:
                continue
        return checked
    
    def _restore_checked_keys(self, checked_keys: Set[str]):
        """恢复勾选状态"""
        for row in range(self.rowCount()):
            try:
                sym_it = self.item(row, 1)
                side_it = self.item(row, 2)
                if not sym_it or not side_it:
                    continue
                sym_text = (sym_it.text() or '').replace('🔒 ', '').strip()
                side_text = (side_it.text() or '').strip()
                ps = 'LONG' if side_text == '多' else 'SHORT'
                key = f"{sym_text}_{ps}"
                if key in (checked_keys or set()):
                    self._set_row_checked(row, True)
            except Exception:
                continue
    
    def _on_item_changed(self, item):
        """监听单元格变化，特别是第0列的勾选状态"""
        try:
            if item is None:
                return
            
            # 只处理第0列（选择列）的勾选状态变化
            if item.column() != 0:
                return
            
            row = item.row()
            
            # 获取该行的symbol
            sym_item = self.item(row, 1)
            if not sym_item:
                return
            
            symbol = (sym_item.text() or '').replace('🔒 ', '').strip()
            if not symbol:
                return
            
            # 获取勾选状态
            checked = (item.checkState() == Qt.Checked)
            
            # 触发信号
            self.boll_monitor_toggled.emit(symbol, checked)
        except Exception:
            pass
    
    def _detect_locked_symbols(self, positions: List[Dict]):
        """检测锁仓币种（同时有多空持仓）"""
        symbol_sides = {}
        for pos in positions:
            symbol = pos.get('symbol', '')
            side = pos.get('position_side', '')
            if not side:
                side = pos.get('positionSide', '')
            side = str(side or '').upper().strip()
            if symbol not in symbol_sides:
                symbol_sides[symbol] = set()
            symbol_sides[symbol].add(side)
        
        self._locked_symbols = {s for s, sides in symbol_sides.items() if len(sides) >= 2}
    
    def _set_row_data(self, row: int, pos: Dict):
        """设置行数据"""
        symbol = pos.get('symbol', '')
        position_side = pos.get('position_side', '')
        if not position_side:
            position_side = pos.get('positionSide', '')
        position_side = str(position_side or '').upper().strip()
        amount = pos.get('amount', 0)
        entry_price = pos.get('entry_price', 0)
        mark_price = pos.get('mark_price', 0)
        pnl = pos.get('pnl', 0)
        leverage = pos.get('leverage', 1)
        is_locked = symbol in self._locked_symbols
        
        # 选择列：使用原生单元格复选框（避免自定义widget导致色块渲染）
        sel_it = QTableWidgetItem('')
        sel_it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
        sel_it.setCheckState(Qt.Unchecked)
        sel_it.setTextAlignment(Qt.AlignCenter)
        self.setItem(row, 0, sel_it)
        
        # 交易对（带锁仓标记）
        if is_locked:
            symbol_text = f"🔒 {symbol}"
        else:
            symbol_text = symbol
        symbol_item = QTableWidgetItem(symbol_text)
        if is_locked:
            symbol_item.setToolTip("锁仓状态：同时持有多空双向仓位")
        self.setItem(row, 1, symbol_item)
        
        # 方向
        side_text = "多" if position_side == "LONG" else "空"
        side_item = QTableWidgetItem(side_text)
        side_item.setTextAlignment(Qt.AlignCenter)
        if position_side == "LONG":
            side_item.setForeground(QColor(DarkTheme.COLORS['profit']))
        else:
            side_item.setForeground(QColor(DarkTheme.COLORS['loss']))
        self.setItem(row, 2, side_item)
        
        # 数量
        amount_item = QTableWidgetItem(f"{amount:.6f}".rstrip('0').rstrip('.'))
        amount_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setItem(row, 3, amount_item)
        
        # 开仓价
        entry_item = QTableWidgetItem(f"{entry_price:.6f}".rstrip('0').rstrip('.'))
        entry_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setItem(row, 4, entry_item)
        
        # 当前价
        mark_item = QTableWidgetItem(f"{mark_price:.6f}".rstrip('0').rstrip('.'))
        mark_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if symbol in self._monitored_symbols:
            mark_item.setForeground(QColor('#8a6d00'))
            mark_item.setBackground(QColor('#fff3b0'))
            f = mark_item.font()
            f.setBold(True)
            mark_item.setFont(f)
        self.setItem(row, 5, mark_item)
        
        # 盈亏
        pnl_text = f"{pnl:+.2f}U"
        pnl_item = QTableWidgetItem(pnl_text)
        pnl_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        pnl_item.setForeground(QColor(DarkTheme.get_profit_color(pnl)))
        self.setItem(row, 6, pnl_item)

        # 实际盈亏（按symbol汇总，不区分腿）
        rv = 0.0
        try:
            rv = float((self._realized_pnl_map or {}).get(str(symbol).upper(), 0.0) or 0.0)
        except Exception:
            rv = 0.0
        real_item = QTableWidgetItem(f"{rv:+.2f}U")
        real_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        real_item.setForeground(QColor(DarkTheme.get_profit_color(rv)))
        self.setItem(row, 7, real_item)
        
        # 杠杆
        lev_item = QTableWidgetItem(f"{leverage}x")
        lev_item.setTextAlignment(Qt.AlignCenter)
        self.setItem(row, 8, lev_item)

        # 跟踪列
        trailing_price = pos.get('trailing_price', '')
        trailing_item = QTableWidgetItem(str(trailing_price or ''))
        trailing_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if trailing_price:
            trailing_item.setForeground(QColor('#2ecc71'))
            trailing_item.setToolTip(str(pos.get('trailing_detail', '') or ''))
        self.setItem(row, 9, trailing_item)

        # 激活
        ps_u = str(position_side or '').upper().strip()

        # 锁仓币对不显示激活列（该列仅用于单腿跟踪委托）
        sym_u2 = ''
        try:
            sym_u2 = str(symbol or '').upper().strip()
        except Exception:
            sym_u2 = ''
        is_locked = False
        try:
            is_locked = bool(sym_u2 and sym_u2 in (self._locked_symbols or set()))
        except Exception:
            is_locked = False

        if is_locked:
            act_item = QTableWidgetItem('')
            act_item.setTextAlignment(Qt.AlignCenter)
            self.setItem(row, 10, act_item)
        else:
            act_price = 0.0
            try:
                act_price = float(trailing_price or 0)
            except Exception:
                act_price = 0.0
            if act_price <= 0:
                try:
                    k = f"{str(symbol).upper()}_{ps_u}"
                    act_price = float((self._planned_trailing_act_map or {}).get(k, 0) or 0)
                except Exception:
                    act_price = 0.0
            activated = False
            try:
                mp = float(mark_price or 0)
            except Exception:
                mp = 0.0
            try:
                if act_price > 0 and ps_u == 'LONG':
                    activated = (mp > 0) and (mp >= float(act_price))
                elif act_price > 0 and ps_u == 'SHORT':
                    activated = (mp > 0) and (mp <= float(act_price))
            except Exception:
                activated = False
            act_item = QTableWidgetItem('已激活' if (act_price > 0 and activated) else ('未激活' if act_price > 0 else ''))
            act_item.setTextAlignment(Qt.AlignCenter)
            try:
                act_item.setToolTip(f"ACT={float(act_price):.8f}".rstrip('0').rstrip('.')) if act_price > 0 else act_item.setToolTip('')
            except Exception:
                pass
            try:
                if act_price > 0:
                    act_item.setForeground(QColor('#16a34a') if activated else QColor('#b45309'))
            except Exception:
                pass
            self.setItem(row, 10, act_item)

        # 止损列
        stop_loss_price = pos.get('stop_loss_price', '')
        stop_loss_item = QTableWidgetItem(str(stop_loss_price or ''))
        stop_loss_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        if stop_loss_price:
            stop_loss_item.setForeground(QColor('#e74c3c'))
            stop_loss_item.setToolTip(str(pos.get('stop_loss_detail', '') or ''))
        self.setItem(row, 11, stop_loss_item)

        margin_u = 0.0
        try:
            margin_u = float(self._get_exchange_margin_u(pos) or 0.0)
        except Exception:
            margin_u = 0.0
        if float(margin_u or 0) <= 0:
            try:
                amt_v = float(amount or 0)
            except Exception:
                amt_v = 0.0
            try:
                entry_v = float(entry_price or 0)
            except Exception:
                entry_v = 0.0
            try:
                lev_v = float(leverage or 1)
            except Exception:
                lev_v = 1.0
            if lev_v <= 0:
                lev_v = 1.0
            try:
                margin_u = abs(amt_v) * entry_v / lev_v
            except Exception:
                margin_u = 0.0
        margin_item = QTableWidgetItem(f"{margin_u:.2f}U")
        margin_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        try:
            margin_item.setToolTip("保证金(交易所返回优先；无字段才估算)")
        except Exception:
            pass
        self.setItem(row, 12, margin_item)

        # 监控摘要
        try:
            txt = str((self._monitor_info_map or {}).get(symbol, '') or '')
        except Exception:
            txt = ''
        monitor_item = QTableWidgetItem(txt)
        monitor_item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.setItem(row, 13, monitor_item)

        # 操作列（按钮对齐行高）
        # 注意：当扩展列隐藏时，不创建cellWidget，避免无意义的UI负担。
        if not self.isColumnHidden(14):
            try:
                w = QWidget(self.viewport())
            except Exception:
                w = QWidget(self)
            lay = QHBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(4)
            lay.addStretch()

            self.setCellWidget(row, 14, w)

        try:
            bg = QColor('#fffde7') if (not bool(is_locked)) else QColor(0, 0, 0, 0)
            for c in range(self.columnCount()):
                if c == 5 and (symbol in self._monitored_symbols):
                    continue
                itc = self.item(row, c)
                if itc is not None:
                    itc.setBackground(bg)
        except Exception:
            pass

    def _on_trailing_clicked(self, symbol: str, position_side: str, amount: float):
        """跟踪委托按钮点击"""
        side = "SELL" if position_side == "LONG" else "BUY"
        self.set_trailing_clicked.emit(symbol, side, amount, position_side)
    
    def _on_stop_loss_clicked(self, symbol: str, position_side: str, amount: float):
        """止损按钮点击"""
        side = "SELL" if position_side == "LONG" else "BUY"
        self.set_stop_loss_clicked.emit(symbol, side, amount, position_side)
    
    def _on_take_profit_clicked(self, symbol: str, position_side: str, amount: float):
        """止盈按钮点击"""
        side = "SELL" if position_side == "LONG" else "BUY"
        self.set_take_profit_clicked.emit(symbol, side, amount, position_side)
    
    def get_selected_positions(self) -> List[Dict]:
        """获取选中的持仓"""
        selected: List[Dict] = []
        pos_by_key: Dict[str, Dict] = {}
        try:
            for p in (self._positions_data or []):
                ps = p.get('position_side')
                if not ps:
                    ps = p.get('positionSide')
                ps = str(ps or '').upper().strip()
                k = f"{p.get('symbol')}_{ps}"
                pos_by_key[k] = p
        except Exception:
            pos_by_key = {}

        for row in range(self.rowCount()):
            it = self.item(row, 0)
            if it is None:
                continue
            try:
                if it.checkState() != Qt.Checked:
                    continue
            except Exception:
                continue

            try:
                sym_it = self.item(row, 1)
                side_it = self.item(row, 2)
                if not sym_it or not side_it:
                    continue
                sym_text = (sym_it.text() or '').replace('🔒 ', '').strip()
                side_text = (side_it.text() or '').strip()
                ps = 'LONG' if side_text == '多' else 'SHORT'
                k = f"{sym_text}_{ps}"
                p = pos_by_key.get(k)
                if isinstance(p, dict):
                    selected.append(p)
            except Exception:
                continue
        return selected
    
    def select_all_long(self):
        """选择所有多仓"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                ps = self._positions_data[row].get('position_side')
                if not ps:
                    ps = self._positions_data[row].get('positionSide')
                if str(ps or '').upper().strip() == 'LONG':
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_all_short(self):
        """选择所有空仓"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                ps = self._positions_data[row].get('position_side')
                if not ps:
                    ps = self._positions_data[row].get('positionSide')
                if str(ps or '').upper().strip() == 'SHORT':
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_all_profit(self):
        """选择所有盈利"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                if self._positions_data[row].get('pnl', 0) > 0:
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_all_loss(self):
        """选择所有亏损"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                if self._positions_data[row].get('pnl', 0) < 0:
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_none(self):
        """取消所有选择"""
        for row in range(self.rowCount()):
            self._set_row_checked(row, False)
    
    def select_all_locked(self):
        """选择所有锁仓币种"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                symbol = self._positions_data[row].get('symbol', '')
                if symbol in self._locked_symbols:
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_all_unlocked(self):
        """选择所有未锁仓币种"""
        for row in range(self.rowCount()):
            if row < len(self._positions_data):
                symbol = self._positions_data[row].get('symbol', '')
                if symbol not in self._locked_symbols:
                    self._set_row_checked(row, True)
                else:
                    self._set_row_checked(row, False)
    
    def select_all(self):
        """全选"""
        for row in range(self.rowCount()):
            self._set_row_checked(row, True)
    
    def _set_row_checked(self, row: int, checked: bool):
        """设置行选中状态"""
        try:
            if row < 0 or row >= self.rowCount():
                return
        except Exception:
            return
        it = self.item(row, 0)
        if it is not None:
            try:
                it.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            except Exception:
                pass
    
    def get_position_stats(self) -> Dict:
        """获取持仓统计"""
        total = len(self._positions_data)
        long_count = sum(1 for p in self._positions_data if p.get('position_side') == 'LONG')
        short_count = sum(1 for p in self._positions_data if p.get('position_side') == 'SHORT')
        locked_count = len(self._locked_symbols)
        
        return {
            'total': total,
            'long': long_count,
            'short': short_count,
            'locked': locked_count
        }
    
    def get_locked_symbols(self) -> Set[str]:
        """获取锁仓币种集合"""
        return self._locked_symbols.copy()
