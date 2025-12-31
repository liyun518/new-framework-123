# -*- coding: utf-8 -*-
"""
背离交易设置对话框 - 配置背离交易系统参数
"""

from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel,
    QPushButton, QCheckBox, QSpinBox, QDoubleSpinBox,
    QListWidget, QLineEdit, QComboBox, QTextEdit
)
from PyQt5.QtCore import Qt


class DivergenceSettingsDialog(QDialog):
    """背离交易设置对话框"""
    
    def __init__(self, detector, trader, parent=None):
        super().__init__(parent)
        self.detector = detector
        self.trader = trader
        self.parent_window = parent
        
        self.setWindowTitle("背离交易系统设置")
        self.setMinimumWidth(700)
        self.setMinimumHeight(600)
        
        self._init_ui()
        self._load_config()
    
    def _init_ui(self):
        """初始化UI"""
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(10, 10, 10, 10)
        
        # 1. 监控控制
        monitor_group = self._create_monitor_group()
        layout.addWidget(monitor_group)
        
        # 2. 币种管理
        symbols_group = self._create_symbols_group()
        layout.addWidget(symbols_group)
        
        # 3. 交易参数和风控参数（同一行）
        params_layout = QHBoxLayout()
        params_layout.setSpacing(10)
        
        trading_group = self._create_trading_group()
        params_layout.addWidget(trading_group)
        
        risk_group = self._create_risk_group()
        params_layout.addWidget(risk_group)
        
        layout.addLayout(params_layout)
        
        # 4. 按钮
        btn_layout = QHBoxLayout()
        
        self.btn_view_stats = QPushButton("📊 查看统计")
        self.btn_view_stats.clicked.connect(self._view_stats)
        btn_layout.addWidget(self.btn_view_stats)
        
        btn_layout.addStretch()
        
        self.btn_save = QPushButton("保存设置")
        self.btn_save.clicked.connect(self._save_config)
        btn_layout.addWidget(self.btn_save)
        
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)
        
        layout.addLayout(btn_layout)
    
    def _create_monitor_group(self):
        """创建监控控制组"""
        group = QGroupBox("监控控制")
        layout = QVBoxLayout()
        layout.setSpacing(6)
        
        # 启用开关
        self.chk_enabled = QCheckBox("启用背离自动交易")
        self.chk_enabled.setChecked(False)
        layout.addWidget(self.chk_enabled)
        
        # 第一行：扫描间隔、最小评分、K线数量
        row1 = QHBoxLayout()
        row1.setSpacing(15)
        
        row1.addWidget(QLabel("扫描间隔:"))
        self.spin_scan_interval = QSpinBox()
        self.spin_scan_interval.setRange(10, 300)
        self.spin_scan_interval.setValue(15)
        self.spin_scan_interval.setSuffix(" 秒")
        self.spin_scan_interval.setFixedWidth(80)
        row1.addWidget(self.spin_scan_interval)
        
        row1.addWidget(QLabel("最小评分:"))
        self.spin_min_score = QSpinBox()
        self.spin_min_score.setRange(0, 100)
        self.spin_min_score.setValue(30)
        self.spin_min_score.setFixedWidth(70)
        row1.addWidget(self.spin_min_score)
        
        row1.addWidget(QLabel("K线数量:"))
        self.spin_kline_limit = QSpinBox()
        self.spin_kline_limit.setRange(50, 500)
        self.spin_kline_limit.setValue(100)
        self.spin_kline_limit.setSingleStep(50)
        self.spin_kline_limit.setFixedWidth(70)
        row1.addWidget(self.spin_kline_limit)
        
        row1.addStretch()
        layout.addLayout(row1)
        
        # 第二行：监控周期
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(QLabel("监控周期:"))
        self.chk_tf_5m = QCheckBox("5m")
        self.chk_tf_15m = QCheckBox("15m")
        self.chk_tf_30m = QCheckBox("30m")
        self.chk_tf_1h = QCheckBox("1h")
        self.chk_tf_15m.setChecked(True)
        self.chk_tf_30m.setChecked(True)
        row2.addWidget(self.chk_tf_5m)
        row2.addWidget(self.chk_tf_15m)
        row2.addWidget(self.chk_tf_30m)
        row2.addWidget(self.chk_tf_1h)
        row2.addStretch()
        layout.addLayout(row2)
        
        # 第三行：指标开关
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        self.chk_use_macd = QCheckBox("MACD背离")
        self.chk_use_macd.setChecked(True)
        self.chk_use_kdj = QCheckBox("KDJ背离")
        self.chk_use_kdj.setChecked(False)
        row3.addWidget(self.chk_use_macd)
        row3.addWidget(self.chk_use_kdj)
        
        row3.addWidget(QLabel("确认模式:"))
        self.combo_div_mode = QComboBox()
        self.combo_div_mode.addItems(["任一背离", "多数确认", "全部确认"])
        self.combo_div_mode.setCurrentIndex(0)
        self.combo_div_mode.setFixedWidth(100)
        row3.addWidget(self.combo_div_mode)
        
        row3.addStretch()
        layout.addLayout(row3)
        
        group.setLayout(layout)
        return group
    
    def _create_symbols_group(self):
        """创建币种管理组"""
        group = QGroupBox("监控币种")
        layout = QVBoxLayout()
        layout.setSpacing(6)
        
        # 第一行：添加币种和快速添加
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        
        row1.addWidget(QLabel("添加:"))
        self.ed_symbol = QLineEdit()
        self.ed_symbol.setPlaceholderText("BTCUSDT")
        self.ed_symbol.setFixedWidth(120)
        row1.addWidget(self.ed_symbol)
        
        self.btn_add_symbol = QPushButton("添加")
        self.btn_add_symbol.setFixedWidth(60)
        self.btn_add_symbol.clicked.connect(self._add_symbol)
        row1.addWidget(self.btn_add_symbol)
        
        self.btn_add_top10 = QPushButton("前10")
        self.btn_add_top10.setFixedWidth(60)
        self.btn_add_top10.clicked.connect(self._add_top10)
        row1.addWidget(self.btn_add_top10)
        
        self.btn_add_top20 = QPushButton("前20")
        self.btn_add_top20.setFixedWidth(60)
        self.btn_add_top20.clicked.connect(self._add_top20)
        row1.addWidget(self.btn_add_top20)
        
        self.btn_remove_symbol = QPushButton("移除")
        self.btn_remove_symbol.setFixedWidth(60)
        self.btn_remove_symbol.clicked.connect(self._remove_symbol)
        row1.addWidget(self.btn_remove_symbol)
        
        self.btn_clear_symbols = QPushButton("清空")
        self.btn_clear_symbols.setFixedWidth(60)
        self.btn_clear_symbols.clicked.connect(self._clear_symbols)
        row1.addWidget(self.btn_clear_symbols)
        
        row1.addStretch()
        layout.addLayout(row1)
        
        # 币种列表
        self.list_symbols = QListWidget()
        self.list_symbols.setMaximumHeight(100)
        layout.addWidget(self.list_symbols)
        
        group.setLayout(layout)
        return group
    
    def _create_trading_group(self):
        """创建交易参数组"""
        group = QGroupBox("交易参数")
        layout = QVBoxLayout()
        layout.setSpacing(6)
        
        # 第一行：保证金、杠杆
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("保证金:"))
        self.spin_order_amount = QDoubleSpinBox()
        self.spin_order_amount.setRange(1, 100000)
        self.spin_order_amount.setValue(5)
        self.spin_order_amount.setSuffix(" U")
        self.spin_order_amount.setFixedWidth(90)
        row1.addWidget(self.spin_order_amount)
        
        row1.addWidget(QLabel("杠杆:"))
        self.spin_leverage = QSpinBox()
        self.spin_leverage.setRange(1, 125)
        self.spin_leverage.setValue(10)
        self.spin_leverage.setFixedWidth(70)
        row1.addWidget(self.spin_leverage)
        row1.addStretch()
        layout.addLayout(row1)
        
        # 第二行：盈亏比、最大止损
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(QLabel("盈亏比:"))
        self.spin_profit_ratio = QDoubleSpinBox()
        self.spin_profit_ratio.setRange(1.0, 5.0)
        self.spin_profit_ratio.setValue(1.5)
        self.spin_profit_ratio.setSingleStep(0.1)
        self.spin_profit_ratio.setFixedWidth(70)
        row2.addWidget(self.spin_profit_ratio)
        
        row2.addWidget(QLabel("最大止损:"))
        self.spin_max_stop_loss = QDoubleSpinBox()
        self.spin_max_stop_loss.setRange(0.5, 5.0)
        self.spin_max_stop_loss.setValue(2.0)
        self.spin_max_stop_loss.setSingleStep(0.1)
        self.spin_max_stop_loss.setSuffix(" %")
        self.spin_max_stop_loss.setFixedWidth(90)
        row2.addWidget(self.spin_max_stop_loss)
        row2.addStretch()
        layout.addLayout(row2)
        
        # 第三行：跟踪委托
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        self.chk_use_trailing = QCheckBox("跟踪止盈")
        self.chk_use_trailing.setChecked(True)
        row3.addWidget(self.chk_use_trailing)
        
        row3.addWidget(QLabel("激活价:"))
        self.spin_trailing_activation = QDoubleSpinBox()
        self.spin_trailing_activation.setRange(0.1, 100.0)
        self.spin_trailing_activation.setValue(1.0)
        self.spin_trailing_activation.setSingleStep(0.1)
        self.spin_trailing_activation.setSuffix(" U")
        self.spin_trailing_activation.setToolTip("跟踪委托激活价格（盈利金额），默认1U")
        self.spin_trailing_activation.setFixedWidth(80)
        row3.addWidget(self.spin_trailing_activation)
        
        row3.addWidget(QLabel("回调率:"))
        self.spin_trailing_callback = QDoubleSpinBox()
        self.spin_trailing_callback.setRange(0.1, 5.0)
        self.spin_trailing_callback.setValue(0.5)
        self.spin_trailing_callback.setSingleStep(0.1)
        self.spin_trailing_callback.setSuffix(" %")
        self.spin_trailing_callback.setToolTip("价格回调多少百分比时触发止盈")
        self.spin_trailing_callback.setFixedWidth(80)
        row3.addWidget(self.spin_trailing_callback)
        row3.addStretch()
        layout.addLayout(row3)
        
        group.setLayout(layout)
        return group
    
    def _create_risk_group(self):
        """创建风控参数组"""
        group = QGroupBox("风控参数")
        layout = QVBoxLayout()
        layout.setSpacing(6)
        
        # 第一行：每笔风险、最大持仓
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(QLabel("每笔风险:"))
        self.spin_risk_per_trade = QDoubleSpinBox()
        self.spin_risk_per_trade.setRange(0.5, 10.0)
        self.spin_risk_per_trade.setValue(2.0)
        self.spin_risk_per_trade.setSingleStep(0.1)
        self.spin_risk_per_trade.setSuffix(" %")
        self.spin_risk_per_trade.setFixedWidth(90)
        row1.addWidget(self.spin_risk_per_trade)
        
        row1.addWidget(QLabel("最大持仓:"))
        self.spin_max_positions = QSpinBox()
        self.spin_max_positions.setRange(1, 20)
        self.spin_max_positions.setValue(5)
        self.spin_max_positions.setFixedWidth(70)
        row1.addWidget(self.spin_max_positions)
        row1.addStretch()
        layout.addLayout(row1)
        
        # 第二行：最大多单、最大空单
        row2 = QHBoxLayout()
        row2.setSpacing(10)
        row2.addWidget(QLabel("最大多单:"))
        self.spin_max_long = QSpinBox()
        self.spin_max_long.setRange(1, 10)
        self.spin_max_long.setValue(3)
        self.spin_max_long.setFixedWidth(70)
        row2.addWidget(self.spin_max_long)
        
        row2.addWidget(QLabel("最大空单:"))
        self.spin_max_short = QSpinBox()
        self.spin_max_short.setRange(1, 10)
        self.spin_max_short.setValue(3)
        self.spin_max_short.setFixedWidth(70)
        row2.addWidget(self.spin_max_short)
        row2.addStretch()
        layout.addLayout(row2)
        
        # 第三行：最大日亏损、最大连续亏损
        row3 = QHBoxLayout()
        row3.setSpacing(10)
        row3.addWidget(QLabel("最大日亏:"))
        self.spin_max_daily_loss = QDoubleSpinBox()
        self.spin_max_daily_loss.setRange(1.0, 20.0)
        self.spin_max_daily_loss.setValue(5.0)
        self.spin_max_daily_loss.setSingleStep(0.5)
        self.spin_max_daily_loss.setSuffix(" %")
        self.spin_max_daily_loss.setFixedWidth(90)
        row3.addWidget(self.spin_max_daily_loss)
        
        row3.addWidget(QLabel("连续亏损:"))
        self.spin_max_consecutive = QSpinBox()
        self.spin_max_consecutive.setRange(1, 10)
        self.spin_max_consecutive.setValue(3)
        self.spin_max_consecutive.setFixedWidth(70)
        row3.addWidget(self.spin_max_consecutive)
        row3.addStretch()
        layout.addLayout(row3)
        
        group.setLayout(layout)
        return group
    
    def _load_config(self):
        """加载配置"""
        if not self.detector or not self.trader:
            return
        
        # 监控配置
        detector_config = self.detector.config
        self.chk_enabled.setChecked(detector_config.get('enabled', False))
        self.spin_scan_interval.setValue(detector_config.get('scan_interval', 30))
        self.spin_min_score.setValue(detector_config.get('min_score', 50))
        self.spin_kline_limit.setValue(detector_config.get('kline_limit', 100))
        
        # 多指标配置
        analyzer_config = self.detector.analyzer.config
        self.chk_use_macd.setChecked(analyzer_config.get('use_macd_divergence', True))
        self.chk_use_kdj.setChecked(analyzer_config.get('use_kdj_divergence', False))
        
        # 确认模式
        mode = analyzer_config.get('divergence_mode', 'any')
        mode_index = {'any': 0, 'majority': 1, 'all': 2}.get(mode, 0)
        self.combo_div_mode.setCurrentIndex(mode_index)
        
        # 周期
        timeframes = detector_config.get('timeframes', [])
        self.chk_tf_5m.setChecked('5m' in timeframes)
        self.chk_tf_15m.setChecked('15m' in timeframes)
        self.chk_tf_30m.setChecked('30m' in timeframes)
        self.chk_tf_1h.setChecked('1h' in timeframes)
        
        # 币种列表
        symbols = detector_config.get('symbols', [])
        self.list_symbols.clear()
        self.list_symbols.addItems(symbols)
        
        # 交易配置
        trader_config = self.trader.config
        self.spin_order_amount.setValue(trader_config.get('order_amount_usdt', 100))
        self.spin_leverage.setValue(trader_config.get('leverage', 10))
        self.spin_profit_ratio.setValue(trader_config.get('profit_ratio', 1.5))
        self.spin_max_stop_loss.setValue(trader_config.get('max_stop_loss_pct', 0.02) * 100)
        self.chk_use_trailing.setChecked(trader_config.get('use_trailing_stop', True))
        self.spin_trailing_activation.setValue(trader_config.get('trailing_activation_price', 1.0))
        self.spin_trailing_callback.setValue(trader_config.get('trailing_callback_rate', 0.5))
        
        # 风控配置
        self.spin_risk_per_trade.setValue(trader_config.get('risk_per_trade', 0.02) * 100)
        self.spin_max_positions.setValue(trader_config.get('max_positions', 5))
        self.spin_max_long.setValue(trader_config.get('max_long_positions', 3))
        self.spin_max_short.setValue(trader_config.get('max_short_positions', 3))
        self.spin_max_daily_loss.setValue(trader_config.get('max_daily_loss', 0.05) * 100)
        self.spin_max_consecutive.setValue(trader_config.get('max_consecutive_losses', 3))
    
    def _save_config(self):
        """保存配置"""
        if not self.detector or not self.trader:
            return
        
        # 收集周期
        timeframes = []
        if self.chk_tf_5m.isChecked():
            timeframes.append('5m')
        if self.chk_tf_15m.isChecked():
            timeframes.append('15m')
        if self.chk_tf_30m.isChecked():
            timeframes.append('30m')
        if self.chk_tf_1h.isChecked():
            timeframes.append('1h')
        
        # 收集币种
        symbols = []
        for i in range(self.list_symbols.count()):
            symbols.append(self.list_symbols.item(i).text())
        
        # 更新监控器配置
        detector_config = {
            'enabled': self.chk_enabled.isChecked(),
            'scan_interval': self.spin_scan_interval.value(),
            'timeframes': timeframes,
            'symbols': symbols,
            'min_score': self.spin_min_score.value(),
            'kline_limit': self.spin_kline_limit.value(),
        }
        self.detector.update_config(detector_config)
        
        # 更新多指标配置
        mode_map = {0: 'any', 1: 'majority', 2: 'all'}
        analyzer_config = {
            'use_macd_divergence': self.chk_use_macd.isChecked(),
            'use_kdj_divergence': self.chk_use_kdj.isChecked(),
            'divergence_mode': mode_map.get(self.combo_div_mode.currentIndex(), 'any'),
        }
        self.detector.analyzer.config.update(analyzer_config)
        
        # 更新交易器配置
        trader_config = {
            'enabled': self.chk_enabled.isChecked(),
            'order_amount_usdt': self.spin_order_amount.value(),
            'leverage': self.spin_leverage.value(),
            'profit_ratio': self.spin_profit_ratio.value(),
            'max_stop_loss_pct': self.spin_max_stop_loss.value() / 100,
            'risk_per_trade': self.spin_risk_per_trade.value() / 100,
            'max_positions': self.spin_max_positions.value(),
            'max_long_positions': self.spin_max_long.value(),
            'max_short_positions': self.spin_max_short.value(),
            'max_daily_loss': self.spin_max_daily_loss.value() / 100,
            'max_consecutive_losses': self.spin_max_consecutive.value(),
            'use_trailing_stop': self.chk_use_trailing.isChecked(),
            'trailing_activation_price': self.spin_trailing_activation.value(),
            'trailing_callback_rate': self.spin_trailing_callback.value(),
        }
        self.trader.update_config(trader_config)
        
        # 启动或停止监控
        if self.chk_enabled.isChecked():
            if not self.detector.config.get('symbols'):
                from PyQt5.QtWidgets import QMessageBox
                QMessageBox.warning(self, "警告", "请先添加监控币种！")
                return
            self.detector.start()
            from PyQt5.QtWidgets import QMessageBox
            QMessageBox.information(
                self, "启动成功", 
                f"✅ 背离自动交易已启动！\n\n"
                f"监控币种: {len(self.detector.config['symbols'])}个\n"
                f"监控周期: {', '.join(self.detector.config['timeframes'])}\n"
                f"扫描间隔: {self.detector.config['scan_interval']}秒\n"
                f"最小评分: {self.detector.config['min_score']}分\n\n"
                f"请查看日志窗口监控运行状态"
            )
        else:
            self.detector.stop()
        
        self.accept()
    
    def _add_symbol(self):
        """添加币种"""
        symbol = self.ed_symbol.text().strip().upper()
        if not symbol:
            return
        
        # 检查是否已存在
        for i in range(self.list_symbols.count()):
            if self.list_symbols.item(i).text() == symbol:
                return
        
        self.list_symbols.addItem(symbol)
        self.ed_symbol.clear()
    
    def _remove_symbol(self):
        """移除选中币种"""
        current_row = self.list_symbols.currentRow()
        if current_row >= 0:
            self.list_symbols.takeItem(current_row)
    
    def _clear_symbols(self):
        """清空所有币种"""
        self.list_symbols.clear()
    
    def _add_top10(self):
        """添加前10币种"""
        top_symbols = [
            'BTCUSDT', 'ETHUSDT', 'BNBUSDT', 'SOLUSDT', 'XRPUSDT',
            'ADAUSDT', 'DOGEUSDT', 'MATICUSDT', 'DOTUSDT', 'AVAXUSDT'
        ]
        for symbol in top_symbols:
            # 检查是否已存在
            exists = False
            for i in range(self.list_symbols.count()):
                if self.list_symbols.item(i).text() == symbol:
                    exists = True
                    break
            if not exists:
                self.list_symbols.addItem(symbol)
    
    def _add_top20(self):
        """添加前20币种"""
        self._add_top10()
        more_symbols = [
            'LINKUSDT', 'UNIUSDT', 'LTCUSDT', 'ATOMUSDT', 'ETCUSDT',
            'XLMUSDT', 'TRXUSDT', 'BCHUSDT', 'FILUSDT', 'APTUSDT'
        ]
        for symbol in more_symbols:
            exists = False
            for i in range(self.list_symbols.count()):
                if self.list_symbols.item(i).text() == symbol:
                    exists = True
                    break
            if not exists:
                self.list_symbols.addItem(symbol)
    
    def _view_stats(self):
        """打开统计面板"""
        try:
            from ui.widgets.divergence_stats_widget import DivergenceStatsWidget
            
            # 创建统计窗口
            self.stats_window = DivergenceStatsWidget(
                self.trader,
                self.detector,
                self
            )
            self.stats_window.setWindowTitle("背离交易统计")
            self.stats_window.resize(800, 600)
            self.stats_window.show()
            
        except Exception as e:
            print(f"❌ 打开统计面板失败: {e}")
