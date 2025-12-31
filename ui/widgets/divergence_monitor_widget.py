# -*- coding: utf-8 -*-
"""
背离监控标签页 - 简化版
左边：监控币种列表
右边：当前持仓列表
"""

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGroupBox,
    QListWidget, QTableWidget, QTableWidgetItem, QPushButton,
    QSplitter, QListWidgetItem
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QFont


class DivergenceMonitorWidget(QWidget):
    """背离监控标签页"""
    
    def __init__(self, detector, trader, parent=None):
        super().__init__(parent)
        self.detector = detector
        self.trader = trader
        
        self._init_ui()
        
        # 定时刷新（每3秒）
        self.refresh_timer = QTimer()
        self.refresh_timer.timeout.connect(self._refresh_data)
        self.refresh_timer.start(3000)
    
    def _init_ui(self):
        """初始化UI"""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        
        # 创建左右分栏
        splitter = QSplitter(Qt.Horizontal)
        
        # 左边：监控币种列表
        left_widget = self._create_monitor_list()
        splitter.addWidget(left_widget)
        
        # 右边：当前持仓列表
        right_widget = self._create_position_list()
        splitter.addWidget(right_widget)
        
        # 设置初始比例（左:右 = 1:2）
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        
        layout.addWidget(splitter)
        
        # 初始刷新
        self._refresh_data()
    
    def _create_monitor_list(self):
        """创建监控币种列表"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # 标题栏
        header = QGroupBox("监控中的币种")
        header_layout = QVBoxLayout()
        
        # 状态标签
        self.lbl_monitor_status = QLabel("⏸️ 未启用")
        self.lbl_monitor_status.setStyleSheet("font-weight: bold; font-size: 13px;")
        header_layout.addWidget(self.lbl_monitor_status)
        
        # 统计信息
        stats_layout = QHBoxLayout()
        self.lbl_symbols_count = QLabel("币种: 0")
        self.lbl_timeframes = QLabel("周期: -")
        stats_layout.addWidget(self.lbl_symbols_count)
        stats_layout.addWidget(self.lbl_timeframes)
        stats_layout.addStretch()
        header_layout.addLayout(stats_layout)
        
        header.setLayout(header_layout)
        layout.addWidget(header)
        
        # 币种列表（可多选）
        self.list_monitor = QListWidget()
        self.list_monitor.setSelectionMode(QListWidget.MultiSelection)
        self.list_monitor.setAlternatingRowColors(True)
        self.list_monitor.setStyleSheet("""
            QListWidget {
                font-size: 12px;
                border: 1px solid #ddd;
            }
            QListWidget::item {
                padding: 8px;
            }
            QListWidget::item:selected {
                background-color: #e3f2fd;
                color: #000;
            }
        """)
        layout.addWidget(self.list_monitor)
        
        # 快速添加币种
        add_layout = QHBoxLayout()
        from PyQt5.QtWidgets import QLineEdit
        self.ed_add_symbol = QLineEdit()
        self.ed_add_symbol.setPlaceholderText("批量添加: BTCUSDT ETHUSDT 或 BTC,ETH")
        self.ed_add_symbol.returnPressed.connect(self._add_symbol)  # 回车添加
        add_layout.addWidget(self.ed_add_symbol)
        
        self.btn_add = QPushButton("➕ 添加")
        self.btn_add.setFixedWidth(60)
        self.btn_add.setToolTip("支持批量添加，用空格或逗号分隔")
        self.btn_add.clicked.connect(self._add_symbol)
        add_layout.addWidget(self.btn_add)
        
        layout.addLayout(add_layout)
        
        # 右键菜单
        self.list_monitor.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list_monitor.customContextMenuRequested.connect(self._show_context_menu)
        
        # 控制按钮
        btn_layout = QHBoxLayout()
        
        self.btn_remove = QPushButton("❌ 删除选中")
        self.btn_remove.clicked.connect(self._remove_selected_symbols)
        btn_layout.addWidget(self.btn_remove)
        
        self.btn_refresh = QPushButton("🔄 刷新")
        self.btn_refresh.clicked.connect(self._refresh_data)
        btn_layout.addWidget(self.btn_refresh)
        
        self.btn_settings = QPushButton("⚙️ 设置")
        self.btn_settings.clicked.connect(self._open_settings)
        btn_layout.addWidget(self.btn_settings)
        
        layout.addLayout(btn_layout)
        
        return widget
    
    def _create_position_list(self):
        """创建持仓列表"""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # 标题栏
        header = QGroupBox("当前持仓")
        header_layout = QVBoxLayout()
        
        # 统计信息
        stats_layout = QHBoxLayout()
        self.lbl_position_count = QLabel("持仓: 0")
        self.lbl_total_pnl = QLabel("总盈亏: 0.00 USDT")
        self.lbl_total_pnl.setStyleSheet("font-weight: bold;")
        stats_layout.addWidget(self.lbl_position_count)
        stats_layout.addWidget(self.lbl_total_pnl)
        stats_layout.addStretch()
        header_layout.addLayout(stats_layout)
        
        header.setLayout(header_layout)
        layout.addWidget(header)
        
        # 持仓表格
        self.table_positions = QTableWidget()
        self.table_positions.setColumnCount(9)
        self.table_positions.setHorizontalHeaderLabels([
            "币种", "方向", "信号", "入场价", "当前价", "盈亏%", 
            "止损", "止盈", "持仓时间"
        ])
        self.table_positions.setAlternatingRowColors(True)
        self.table_positions.setStyleSheet("""
            QTableWidget {
                font-size: 11px;
                gridline-color: #ddd;
            }
            QHeaderView::section {
                background-color: #f5f5f5;
                padding: 5px;
                border: 1px solid #ddd;
                font-weight: bold;
            }
        """)
        
        # 设置列宽
        self.table_positions.setColumnWidth(0, 100)  # 币种
        self.table_positions.setColumnWidth(1, 60)   # 方向
        self.table_positions.setColumnWidth(2, 80)   # 信号
        self.table_positions.setColumnWidth(3, 90)   # 入场价
        self.table_positions.setColumnWidth(4, 90)   # 当前价
        self.table_positions.setColumnWidth(5, 80)   # 盈亏%
        self.table_positions.setColumnWidth(6, 90)   # 止损
        self.table_positions.setColumnWidth(7, 90)   # 止盈
        self.table_positions.setColumnWidth(8, 100)  # 持仓时间
        
        layout.addWidget(self.table_positions)
        
        # 操作按钮
        btn_layout = QHBoxLayout()
        
        self.btn_close_selected = QPushButton("❌ 平仓选中")
        self.btn_close_selected.clicked.connect(self._close_selected_position)
        btn_layout.addWidget(self.btn_close_selected)
        
        self.btn_close_all = QPushButton("⚠️ 全部平仓")
        self.btn_close_all.clicked.connect(self._close_all_positions)
        self.btn_close_all.setStyleSheet("background-color: #dc2626; color: white;")
        btn_layout.addWidget(self.btn_close_all)
        
        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        
        return widget
    
    def _refresh_data(self):
        """刷新数据"""
        if not self.detector or not self.trader:
            return
        
        try:
            # 1. 更新监控状态
            self._refresh_monitor_status()
            
            # 2. 更新持仓列表
            self._refresh_positions()
            
        except Exception as e:
            print(f"❌ [背离监控] 刷新错误: {e}")
    
    def _refresh_monitor_status(self):
        """刷新监控状态"""
        try:
            status = self.detector.get_status()
            
            # 更新状态
            if status.get('enabled', False):
                self.lbl_monitor_status.setText("✅ 监控运行中")
                self.lbl_monitor_status.setStyleSheet(
                    "font-weight: bold; font-size: 13px; color: #059669;"
                )
            else:
                self.lbl_monitor_status.setText("⏸️ 监控已停止")
                self.lbl_monitor_status.setStyleSheet(
                    "font-weight: bold; font-size: 13px; color: #dc2626;"
                )
            
            # 更新币种数量
            symbols_count = status.get('symbols_count', 0)
            self.lbl_symbols_count.setText(f"币种: {symbols_count}")
            
            # 更新周期
            timeframes = status.get('timeframes', [])
            tf_text = ", ".join(timeframes) if timeframes else "-"
            self.lbl_timeframes.setText(f"周期: {tf_text}")
            
            # 更新监控列表
            symbols = self.detector.config.get('symbols', [])
            self.list_monitor.clear()
            
            for symbol in symbols:
                item = QListWidgetItem(f"📊 {symbol}")
                
                # 检查是否有持仓
                if symbol in self.trader.active_positions:
                    item.setText(f"🟢 {symbol} (已开仓)")
                    item.setForeground(QColor('#059669'))
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                
                self.list_monitor.addItem(item)
            
        except Exception as e:
            print(f"❌ [背离监控] 刷新监控状态错误: {e}")
    
    def _refresh_positions(self):
        """刷新持仓列表"""
        try:
            positions = self.trader.active_positions
            
            self.table_positions.setRowCount(len(positions))
            
            # 更新持仓数量
            self.lbl_position_count.setText(f"持仓: {len(positions)}")
            
            # 计算总盈亏（简化版，实际需要查询实时价格）
            total_pnl = 0.0
            
            for row, (symbol, pos) in enumerate(positions.items()):
                # 币种
                self.table_positions.setItem(row, 0, QTableWidgetItem(symbol))
                
                # 方向
                side = pos.get('side', '')
                side_item = QTableWidgetItem(side)
                if side == 'LONG':
                    side_item.setForeground(QColor('#059669'))
                else:
                    side_item.setForeground(QColor('#dc2626'))
                font = QFont()
                font.setBold(True)
                side_item.setFont(font)
                self.table_positions.setItem(row, 1, side_item)
                
                # 信号强度
                signal_type = pos.get('signal_type', '')
                strength = pos.get('signal_strength', 'weak')
                strength_map = {
                    'strong': '💪强',
                    'medium': '📈中',
                    'weak': '↗弱'
                }
                signal_text = f"{strength_map.get(strength, '弱')}"
                if signal_type == 'bearish':
                    signal_text += "顶背离"
                else:
                    signal_text += "底背离"
                self.table_positions.setItem(row, 2, QTableWidgetItem(signal_text))
                
                # 入场价
                entry_price = pos.get('entry_price', 0)
                self.table_positions.setItem(row, 3, QTableWidgetItem(f"{entry_price:.4f}"))
                
                # 当前价（简化版，使用入场价）
                current_price = entry_price  # 实际应该查询实时价格
                self.table_positions.setItem(row, 4, QTableWidgetItem(f"{current_price:.4f}"))
                
                # 盈亏%（简化版）
                pnl_pct = 0.0  # 实际应该计算
                pnl_item = QTableWidgetItem(f"{pnl_pct:+.2f}%")
                if pnl_pct > 0:
                    pnl_item.setForeground(QColor('#059669'))
                elif pnl_pct < 0:
                    pnl_item.setForeground(QColor('#dc2626'))
                self.table_positions.setItem(row, 5, pnl_item)
                
                # 止损
                stop_loss = pos.get('stop_loss', 0)
                self.table_positions.setItem(row, 6, QTableWidgetItem(f"{stop_loss:.4f}"))
                
                # 止盈
                take_profit = pos.get('take_profit', 0)
                self.table_positions.setItem(row, 7, QTableWidgetItem(f"{take_profit:.4f}"))
                
                # 持仓时间
                import time
                entry_time = pos.get('entry_time', 0)
                holding_seconds = int(time.time() - entry_time)
                holding_minutes = holding_seconds // 60
                holding_hours = holding_minutes // 60
                if holding_hours > 0:
                    holding_text = f"{holding_hours}h {holding_minutes % 60}m"
                else:
                    holding_text = f"{holding_minutes}m"
                self.table_positions.setItem(row, 8, QTableWidgetItem(holding_text))
            
            # 更新总盈亏
            self.lbl_total_pnl.setText(f"总盈亏: {total_pnl:+.2f} USDT")
            if total_pnl > 0:
                self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #059669;")
            elif total_pnl < 0:
                self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #dc2626;")
            else:
                self.lbl_total_pnl.setStyleSheet("font-weight: bold; color: #6b7280;")
            
        except Exception as e:
            print(f"❌ [背离监控] 刷新持仓错误: {e}")
    
    def _open_settings(self):
        """打开设置对话框"""
        try:
            from ui.widgets.divergence_settings_dialog import DivergenceSettingsDialog
            
            dialog = DivergenceSettingsDialog(
                self.detector,
                self.trader,
                self
            )
            dialog.exec_()
            
            # 刷新数据
            self._refresh_data()
            
        except Exception as e:
            print(f"❌ 打开设置对话框失败: {e}")
    
    def _close_selected_position(self):
        """平仓选中的持仓"""
        try:
            current_row = self.table_positions.currentRow()
            if current_row < 0:
                return
            
            symbol_item = self.table_positions.item(current_row, 0)
            if not symbol_item:
                return
            
            symbol = symbol_item.text()
            
            # 确认对话框
            from PyQt5.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self,
                '确认平仓',
                f'确定要平仓 {symbol} 吗？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            
            if reply == QMessageBox.Yes:
                self.trader._close_position(symbol, '手动平仓')
                self._refresh_data()
                
        except Exception as e:
            print(f"❌ [背离监控] 平仓失败: {e}")
    
    def _close_all_positions(self):
        """全部平仓"""
        try:
            if not self.trader.active_positions:
                return
            
            # 确认对话框
            from PyQt5.QtWidgets import QMessageBox
            reply = QMessageBox.warning(
                self,
                '确认全部平仓',
                f'确定要平仓所有 {len(self.trader.active_positions)} 个持仓吗？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            
            if reply == QMessageBox.Yes:
                symbols = list(self.trader.active_positions.keys())
                for symbol in symbols:
                    self.trader._close_position(symbol, '批量平仓')
                
                self._refresh_data()
                
        except Exception as e:
            print(f"❌ [背离监控] 批量平仓失败: {e}")
    
    def _add_symbol(self):
        """批量添加币种到监控列表"""
        try:
            input_text = self.ed_add_symbol.text().strip().upper()
            if not input_text:
                return
            
            # 支持空格、逗号、分号分隔
            import re
            symbols = re.split(r'[,，;\s]+', input_text)
            symbols = [s.strip() for s in symbols if s.strip()]
            
            if not symbols:
                return
            
            # 自动补全USDT后缀
            processed_symbols = []
            for symbol in symbols:
                if not symbol.endswith('USDT'):
                    symbol = symbol + 'USDT'
                processed_symbols.append(symbol)
            
            # 获取当前配置
            current_symbols = self.detector.config.get('symbols', [])
            
            # 添加新币种（去重）
            added_count = 0
            skipped = []
            for symbol in processed_symbols:
                if symbol in current_symbols:
                    skipped.append(symbol)
                else:
                    current_symbols.append(symbol)
                    added_count += 1
            
            # 更新配置
            if added_count > 0:
                self.detector.update_config({'symbols': current_symbols})
                print(f"✅ 已添加 {added_count} 个币种到监控列表")
            
            if skipped:
                print(f"⚠️ 已跳过 {len(skipped)} 个重复币种: {', '.join(skipped[:3])}{'...' if len(skipped) > 3 else ''}")
            
            # 清空输入框
            self.ed_add_symbol.clear()
            
            # 刷新显示
            self._refresh_data()
            
        except Exception as e:
            print(f"❌ 添加币种失败: {e}")
    
    def _remove_selected_symbols(self):
        """删除选中的币种"""
        try:
            selected_items = self.list_monitor.selectedItems()
            if not selected_items:
                return
            
            # 确认对话框
            from PyQt5.QtWidgets import QMessageBox
            reply = QMessageBox.question(
                self,
                '确认删除',
                f'确定要删除选中的 {len(selected_items)} 个币种吗？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            
            if reply == QMessageBox.Yes:
                # 获取要删除的币种
                symbols_to_remove = []
                for item in selected_items:
                    text = item.text()
                    # 提取币种名称（去掉emoji和状态）
                    symbol = text.replace('📊', '').replace('🟢', '').replace('(已开仓)', '').strip()
                    symbols_to_remove.append(symbol)
                
                # 从配置中删除
                current_symbols = self.detector.config.get('symbols', [])
                for symbol in symbols_to_remove:
                    if symbol in current_symbols:
                        current_symbols.remove(symbol)
                
                self.detector.update_config({'symbols': current_symbols})
                
                # 刷新显示
                self._refresh_data()
                
                print(f"✅ 已删除 {len(symbols_to_remove)} 个币种")
                
        except Exception as e:
            print(f"❌ 删除币种失败: {e}")
    
    def _show_context_menu(self, position):
        """显示右键菜单"""
        try:
            item = self.list_monitor.itemAt(position)
            if not item:
                return
            
            from PyQt5.QtWidgets import QMenu
            menu = QMenu(self)
            
            # 删除此币种
            delete_action = menu.addAction("❌ 删除此币种")
            
            # 显示菜单
            action = menu.exec_(self.list_monitor.mapToGlobal(position))
            
            if action == delete_action:
                self._remove_single_symbol(item)
                
        except Exception as e:
            print(f"❌ 显示右键菜单失败: {e}")
    
    def _remove_single_symbol(self, item):
        """删除单个币种"""
        try:
            text = item.text()
            # 提取币种名称（去掉emoji和状态）
            symbol = text.replace('📊', '').replace('🟢', '').replace('(已开仓)', '').strip()
            
            # 从配置中删除
            current_symbols = self.detector.config.get('symbols', [])
            if symbol in current_symbols:
                current_symbols.remove(symbol)
                self.detector.update_config({'symbols': current_symbols})
                
                # 刷新显示
                self._refresh_data()
                
                print(f"✅ 已删除 {symbol}")
            
        except Exception as e:
            print(f"❌ 删除币种失败: {e}")
    
    def closeEvent(self, event):
        """关闭事件"""
        self.refresh_timer.stop()
        super().closeEvent(event)
