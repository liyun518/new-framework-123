# -*- coding: utf-8 -*-
"""
背离交易统计面板 - 显示实时交易数据和持仓信息
"""

from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, 
    QGroupBox, QTableWidget, QTableWidgetItem, QPushButton
)
from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor


class DivergenceStatsWidget(QWidget):
    """背离交易统计面板"""
    
    def __init__(self, trader, detector, parent=None):
        super().__init__(parent)
        self.trader = trader
        self.detector = detector
        
        self._init_ui()
        
        # 定时刷新（每5秒）
        self.refresh_timer = QTimer()
        self.refresh_timer.timeout.connect(self._refresh_stats)
        self.refresh_timer.start(5000)
    
    def _init_ui(self):
        """初始化UI"""
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        
        # 1. 监控状态
        status_group = self._create_status_group()
        layout.addWidget(status_group)
        
        # 2. 交易统计
        stats_group = self._create_stats_group()
        layout.addWidget(stats_group)
        
        # 3. 当前持仓
        positions_group = self._create_positions_group()
        layout.addWidget(positions_group)
        
        # 4. 控制按钮
        btn_layout = QHBoxLayout()
        
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self._refresh_stats)
        btn_layout.addWidget(self.btn_refresh)
        
        self.btn_clear_stats = QPushButton("重置统计")
        self.btn_clear_stats.clicked.connect(self._clear_stats)
        btn_layout.addWidget(self.btn_clear_stats)
        
        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        
        # 初始刷新
        self._refresh_stats()
    
    def _create_status_group(self):
        """创建监控状态组"""
        group = QGroupBox("监控状态")
        layout = QVBoxLayout()
        
        # 启用状态
        status_layout = QHBoxLayout()
        status_layout.addWidget(QLabel("监控状态:"))
        self.lbl_monitor_status = QLabel("未启用")
        self.lbl_monitor_status.setStyleSheet("font-weight: bold; color: #dc2626;")
        status_layout.addWidget(self.lbl_monitor_status)
        status_layout.addStretch()
        layout.addLayout(status_layout)
        
        # 监控币种数
        symbols_layout = QHBoxLayout()
        symbols_layout.addWidget(QLabel("监控币种:"))
        self.lbl_symbols_count = QLabel("0")
        symbols_layout.addWidget(self.lbl_symbols_count)
        symbols_layout.addStretch()
        layout.addLayout(symbols_layout)
        
        # 扫描间隔
        interval_layout = QHBoxLayout()
        interval_layout.addWidget(QLabel("扫描间隔:"))
        self.lbl_scan_interval = QLabel("30秒")
        interval_layout.addWidget(self.lbl_scan_interval)
        interval_layout.addStretch()
        layout.addLayout(interval_layout)
        
        group.setLayout(layout)
        return group
    
    def _create_stats_group(self):
        """创建交易统计组"""
        group = QGroupBox("交易统计")
        layout = QVBoxLayout()
        
        # 第一行：总交易数、胜率
        row1 = QHBoxLayout()
        
        row1.addWidget(QLabel("总交易:"))
        self.lbl_total_trades = QLabel("0")
        self.lbl_total_trades.setStyleSheet("font-weight: bold; font-size: 14px;")
        row1.addWidget(self.lbl_total_trades)
        
        row1.addWidget(QLabel("  |  胜率:"))
        self.lbl_win_rate = QLabel("0%")
        self.lbl_win_rate.setStyleSheet("font-weight: bold; font-size: 14px;")
        row1.addWidget(self.lbl_win_rate)
        
        row1.addStretch()
        layout.addLayout(row1)
        
        # 第二行：盈利、亏损
        row2 = QHBoxLayout()
        
        row2.addWidget(QLabel("盈利单:"))
        self.lbl_winning_trades = QLabel("0")
        self.lbl_winning_trades.setStyleSheet("color: #059669;")
        row2.addWidget(self.lbl_winning_trades)
        
        row2.addWidget(QLabel("  |  亏损单:"))
        self.lbl_losing_trades = QLabel("0")
        self.lbl_losing_trades.setStyleSheet("color: #dc2626;")
        row2.addWidget(self.lbl_losing_trades)
        
        row2.addStretch()
        layout.addLayout(row2)
        
        # 第三行：总盈亏、日盈亏
        row3 = QHBoxLayout()
        
        row3.addWidget(QLabel("总盈亏:"))
        self.lbl_total_profit = QLabel("0.00 USDT")
        self.lbl_total_profit.setStyleSheet("font-weight: bold;")
        row3.addWidget(self.lbl_total_profit)
        
        row3.addWidget(QLabel("  |  日盈亏:"))
        self.lbl_daily_pnl = QLabel("0.00 USDT")
        self.lbl_daily_pnl.setStyleSheet("font-weight: bold;")
        row3.addWidget(self.lbl_daily_pnl)
        
        row3.addStretch()
        layout.addLayout(row3)
        
        # 第四行：连续亏损
        row4 = QHBoxLayout()
        row4.addWidget(QLabel("连续亏损:"))
        self.lbl_consecutive_losses = QLabel("0")
        row4.addWidget(self.lbl_consecutive_losses)
        row4.addStretch()
        layout.addLayout(row4)
        
        group.setLayout(layout)
        return group
    
    def _create_positions_group(self):
        """创建持仓列表组"""
        group = QGroupBox("当前持仓")
        layout = QVBoxLayout()
        
        # 持仓表格
        self.table_positions = QTableWidget()
        self.table_positions.setColumnCount(7)
        self.table_positions.setHorizontalHeaderLabels([
            "币种", "方向", "入场价", "止损", "止盈", "持仓时间", "信号强度"
        ])
        self.table_positions.setMaximumHeight(200)
        self.table_positions.setAlternatingRowColors(True)
        
        layout.addWidget(self.table_positions)
        
        group.setLayout(layout)
        return group
    
    def _refresh_stats(self):
        """刷新统计数据"""
        if not self.trader or not self.detector:
            return
        
        try:
            # 1. 更新监控状态
            detector_status = self.detector.get_status()
            if detector_status.get('enabled', False):
                self.lbl_monitor_status.setText("✅ 运行中")
                self.lbl_monitor_status.setStyleSheet("font-weight: bold; color: #059669;")
            else:
                self.lbl_monitor_status.setText("⏸️ 已停止")
                self.lbl_monitor_status.setStyleSheet("font-weight: bold; color: #dc2626;")
            
            self.lbl_symbols_count.setText(str(detector_status.get('symbols_count', 0)))
            self.lbl_scan_interval.setText(f"{detector_status.get('scan_interval', 30)}秒")
            
            # 2. 更新交易统计
            stats = self.trader.get_stats()
            
            self.lbl_total_trades.setText(str(stats.get('total_trades', 0)))
            self.lbl_winning_trades.setText(str(stats.get('winning_trades', 0)))
            self.lbl_losing_trades.setText(str(stats.get('losing_trades', 0)))
            
            win_rate = stats.get('win_rate', 0) * 100
            self.lbl_win_rate.setText(f"{win_rate:.1f}%")
            if win_rate >= 70:
                self.lbl_win_rate.setStyleSheet("font-weight: bold; font-size: 14px; color: #059669;")
            elif win_rate >= 50:
                self.lbl_win_rate.setStyleSheet("font-weight: bold; font-size: 14px; color: #f59e0b;")
            else:
                self.lbl_win_rate.setStyleSheet("font-weight: bold; font-size: 14px; color: #dc2626;")
            
            total_profit = stats.get('total_profit', 0)
            self.lbl_total_profit.setText(f"{total_profit:.2f} USDT")
            if total_profit > 0:
                self.lbl_total_profit.setStyleSheet("font-weight: bold; color: #059669;")
            elif total_profit < 0:
                self.lbl_total_profit.setStyleSheet("font-weight: bold; color: #dc2626;")
            else:
                self.lbl_total_profit.setStyleSheet("font-weight: bold; color: #6b7280;")
            
            daily_pnl = self.trader.daily_pnl
            self.lbl_daily_pnl.setText(f"{daily_pnl:.2f} USDT")
            if daily_pnl > 0:
                self.lbl_daily_pnl.setStyleSheet("font-weight: bold; color: #059669;")
            elif daily_pnl < 0:
                self.lbl_daily_pnl.setStyleSheet("font-weight: bold; color: #dc2626;")
            else:
                self.lbl_daily_pnl.setStyleSheet("font-weight: bold; color: #6b7280;")
            
            consecutive_losses = self.trader.consecutive_losses
            self.lbl_consecutive_losses.setText(str(consecutive_losses))
            if consecutive_losses >= 3:
                self.lbl_consecutive_losses.setStyleSheet("color: #dc2626; font-weight: bold;")
            else:
                self.lbl_consecutive_losses.setStyleSheet("color: #6b7280;")
            
            # 3. 更新持仓列表
            self._refresh_positions()
            
        except Exception as e:
            print(f"❌ [背离统计] 刷新错误: {e}")
    
    def _refresh_positions(self):
        """刷新持仓列表"""
        try:
            positions = self.trader.active_positions
            
            self.table_positions.setRowCount(len(positions))
            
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
                self.table_positions.setItem(row, 1, side_item)
                
                # 入场价
                entry_price = pos.get('entry_price', 0)
                self.table_positions.setItem(row, 2, QTableWidgetItem(f"{entry_price:.4f}"))
                
                # 止损
                stop_loss = pos.get('stop_loss', 0)
                self.table_positions.setItem(row, 3, QTableWidgetItem(f"{stop_loss:.4f}"))
                
                # 止盈
                take_profit = pos.get('take_profit', 0)
                self.table_positions.setItem(row, 4, QTableWidgetItem(f"{take_profit:.4f}"))
                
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
                self.table_positions.setItem(row, 5, QTableWidgetItem(holding_text))
                
                # 信号强度
                strength = pos.get('signal_strength', 'weak')
                strength_map = {'strong': '强', 'medium': '中', 'weak': '弱'}
                self.table_positions.setItem(row, 6, QTableWidgetItem(strength_map.get(strength, '弱')))
            
            # 调整列宽
            self.table_positions.resizeColumnsToContents()
            
        except Exception as e:
            print(f"❌ [背离统计] 刷新持仓错误: {e}")
    
    def _clear_stats(self):
        """重置统计数据"""
        try:
            # 重置交易器统计
            self.trader.stats = {
                'total_trades': 0,
                'winning_trades': 0,
                'losing_trades': 0,
                'total_profit': 0.0,
                'win_rate': 0.0
            }
            self.trader.daily_pnl = 0.0
            self.trader.daily_trades = []
            self.trader.consecutive_losses = 0
            
            # 刷新显示
            self._refresh_stats()
            
            print("✅ [背离统计] 统计数据已重置")
        except Exception as e:
            print(f"❌ [背离统计] 重置统计错误: {e}")
    
    def closeEvent(self, event):
        """关闭事件"""
        self.refresh_timer.stop()
        super().closeEvent(event)
